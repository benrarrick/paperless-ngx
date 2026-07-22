# Dynamic Ollama Context Selection

## Context

Today, one Django setting — `AIConfig.llm_context_size` (`PAPERLESS_AI_LLM_CONTEXT_SIZE`, default 8192) — drives three unrelated things at once: the generation LLM's `num_ctx` (`paperless_ai/client.py`), the embedding model's `num_ctx` (`paperless_ai/embedding.py`), and the RAG `PromptHelper`'s truncation budget (`paperless_ai/indexing.py`). There's no way to run generation at a smaller context for short documents (cheaper, faster) while keeping it larger for long ones, without either wasting context on every short-document call or truncating long documents that need more room — and any context change would also perturb the embedding model, which must stay fixed.

Separately, this fork's nightly-batch app (`paperless_ai_batch/`) already has its own **character-count** based direct/chunked dispatch (`AI_DIRECT_ANALYSIS_CHARS`, `AI_CHUNK_CHARS`) that doesn't know anything about token budgets or `num_ctx`.

The goal: pick a context size (4096 or 8192) once per document analysis job, based on an actual token estimate of the full request (system prompt + instructions + taxonomy hint + filename + document content + RAG excerpts + JSON schema overhead), and use that same context for every LLM call in that job (direct call, or every chunk + synthesis + localization) — so Ollama's model stays loaded at one `num_ctx` for the whole job instead of reloading between calls. Still one Ollama server, one model name — no per-context systemd services or Modelfile aliases. The existing cross-process request lock (`AIClient.serialize_llm_access`, added in a very recent commit to prevent concurrent Ollama calls from returning each other's responses) already guarantees one Ollama request at a time and is reused as-is.

**Scope for this pass**: the nightly-batch/live-classification path (`paperless_ai_batch/analysis.py: analyze_document()`), which is the actual "one document job" the goal statement describes and the only place that currently reuses one `AIClient` across multiple calls. RAG document chat (`paperless_ai/chat.py`) is explicitly deferred to a follow-up: its generation flows through llama_index's `RetrieverQueryEngine`/`response_synthesizer` abstraction rather than `AIClient.run_llm_query`, so giving it the same policy requires switching that abstraction to an explicit retrieve-then-synthesize flow (to allow trimming retrieved evidence) and it's unverified whether Ollama's native duration/token fields are reachable through the streaming response for logging. Chat keeps using its current static `config.llm_context_size` for now.

Embeddings (`embeddinggemma`, `num_ctx` from `AIConfig.llm_context_size`, chunk size 1024) get **zero changes** — they never go through `AIClient`, and nothing in this plan touches `AIConfig.llm_context_size` or `embedding.py`.

## Context profiles (hardcoded constants, not new settings)

The spec gives seven fixed literals and calls out "one model name, one Ollama service" — making these env-tunable would reintroduce per-deployment drift, so they become plain module constants:

```python
STANDARD_CONTEXT = 4096
EXTENDED_CONTEXT = 8192
DIRECT_4K_LIMIT = 3000
DIRECT_8K_LIMIT = 6800
OUTPUT_RESERVE_4K = 600
OUTPUT_RESERVE_8K = 700
EXTENDED_CHUNK_TARGET = 5500          # tokens
CHARS_PER_TOKEN = 4                   # estimate_tokens() divisor
```

**Selection policy** (confirmed): `estimated_input_tokens` is the *pure input* estimate — system prompt + instructions + taxonomy hint + filename + content + RAG excerpts + JSON schema overhead — with **no** reserve folded into the comparison (`DIRECT_4K_LIMIT`/`DIRECT_8K_LIMIT` already sit comfortably below `STANDARD_CONTEXT`/`EXTENDED_CONTEXT`, leaving headroom for the reserve). `OUTPUT_RESERVE_4K`/`OUTPUT_RESERVE_8K` are used **only downstream**, as `num_output` when the chosen tier's prompt is actually truncated/built:

```python
if estimated_input_tokens <= DIRECT_4K_LIMIT: context, strategy = 4096, "direct"
elif estimated_input_tokens <= DIRECT_8K_LIMIT: context, strategy = 8192, "direct"
else: context, strategy = 8192, "chunked"
```

**Token estimation**: `estimate_tokens(text) = ceil(len(text) / CHARS_PER_TOKEN)`, not tiktoken. Neither llama3.1 nor embeddinggemma use a tiktoken vocabulary, so a tiktoken count would be false precision for the wrong tokenizer, not a materially more accurate one. The thresholds already carry large safety margins (1096 and 1392 tokens of headroom before the respective context ceiling), and `indexing.truncate_content()` (a real tiktoken-backed splitter, already in the codebase) remains the hard downstream cap regardless of how good the tier-selection estimate is — so a coarse estimate can only cause a sub-optimal tier choice, never an oversized prompt reaching Ollama.

## Merging the new token policy with the existing char-based settings

`paperless_ai_batch` already has `AI_DIRECT_ANALYSIS_CHARS` (default 10000) and `AI_CHUNK_CHARS` (default 7000) driving a char-based direct/chunked split. Rather than two independent mechanisms that can disagree, or deleting the settings outright, they get **repurposed to cooperate with the token policy instead of competing with it**:

1. **`AI_CHUNK_CHARS`** stays exactly as-is mechanically (still fed into `chunking.py`'s unchanged paragraph-aware/overlap-aware splitter), but its *default* in `settings/__init__.py` changes from the arbitrary `7000` to `EXTENDED_CHUNK_TARGET * CHARS_PER_TOKEN = 22000`, so the out-of-the-box chunk size matches the new token target. Still operator-overridable via the env var exactly as today.

2. **`AI_DIRECT_ANALYSIS_CHARS`** stops being an independent direct/chunked *decision* and becomes a cheap **pre-filter that gates whether to bother computing RAG excerpts before running the real token estimate**. RAG context (`get_context_for_document`, a real vector similarity search) is only used by the *direct* prompt — chunked excerpts never include it. So:
   - `maybe_direct = len(content) <= config.direct_analysis_chars`
   - Only call `get_context_for_document(...)` when `maybe_direct` is true (and RAG is enabled) — otherwise pass `rag_excerpts=""` into the token estimate.
   - The token-based `select_context(...)` result is *always* the authoritative direct/chunked/context-size decision — the char check never overrides it, it only decides whether the (comparatively expensive) vector search is worth attempting first.
   - Its default also changes from `10000` to `DIRECT_8K_LIMIT * CHARS_PER_TOKEN = 27200`, so in the common case (taxonomy hint + schema overhead are small, bounded terms) the gate and the real decision agree almost exactly; a boundary mismatch is harmless — worst case, a request that turns out to be "direct" after all just runs without RAG excerpts for that one call, no correctness bug.

   Add a small consistency guard test (`test_settings.py` or alongside `test_context_policy.py`) asserting `django_settings.AI_DIRECT_ANALYSIS_CHARS == DIRECT_8K_LIMIT * CHARS_PER_TOKEN` and `django_settings.AI_CHUNK_CHARS == EXTENDED_CHUNK_TARGET * CHARS_PER_TOKEN`, so the two systems can't silently drift apart again. (Values are duplicated as literals in `settings/__init__.py` rather than imported from `context_policy.py`, since Django settings modules shouldn't import app code at settings-load time — the guard test is what keeps them honest instead.)

No changes to `AI_CHUNK_OVERLAP_CHARS`, `AI_MAX_CHUNKS`, or `AI_CHUNKING_VERSION` — orthogonal to context sizing.

## New module: `src/paperless_ai/context_policy.py`

No Django-model/settings imports (keeps it a cheap, pure, independently-testable module).

```python
import json
import math
from dataclasses import dataclass

from paperless_ai.base_model import DocumentClassifierSchema

LLM_SYSTEM_PROMPT = ...   # moved here verbatim from client.py (see below for why)

STANDARD_CONTEXT = 4096
EXTENDED_CONTEXT = 8192
DIRECT_4K_LIMIT = 3000
DIRECT_8K_LIMIT = 6800
OUTPUT_RESERVE_4K = 600
OUTPUT_RESERVE_8K = 700
EXTENDED_CHUNK_TARGET = 5500
CHARS_PER_TOKEN = 4

JSON_SCHEMA_OVERHEAD_TOKENS = estimate_tokens(
    json.dumps(DocumentClassifierSchema.model_json_schema()),
)  # computed once at import


@dataclass(frozen=True)
class ContextSelection:
    context_size: int   # STANDARD_CONTEXT | EXTENDED_CONTEXT
    strategy: str        # "direct" | "chunked"
    estimated_input_tokens: int


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN) if text else 0


def select_context(
    *, instructions: str, taxonomy_hint: str = "", filename: str = "",
    content: str, rag_excerpts: str = "",
) -> ContextSelection:
    base = (
        estimate_tokens(LLM_SYSTEM_PROMPT)
        + estimate_tokens(instructions)
        + estimate_tokens(taxonomy_hint)
        + estimate_tokens(filename)
        + estimate_tokens(content)
        + estimate_tokens(rag_excerpts)
        + JSON_SCHEMA_OVERHEAD_TOKENS
    )
    if base <= DIRECT_4K_LIMIT:
        return ContextSelection(STANDARD_CONTEXT, "direct", base)
    if base <= DIRECT_8K_LIMIT:
        return ContextSelection(EXTENDED_CONTEXT, "direct", base)
    return ContextSelection(EXTENDED_CONTEXT, "chunked", base)


def extended_chunk_chars() -> int:
    return EXTENDED_CHUNK_TARGET * CHARS_PER_TOKEN
```

**Why `LLM_SYSTEM_PROMPT` moves here from `client.py`**: `client.py` needs `context_policy`'s constants (`STANDARD_CONTEXT`/`EXTENDED_CONTEXT`) for its per-tier client cache, and `context_policy.py` needs the system prompt text for the estimate — importing `LLM_SYSTEM_PROMPT` from `client.py` into `context_policy.py` while `client.py` imports constants back would be circular. Moving the constant breaks the cycle (`context_policy.py` has zero dependency on `client.py`). `client.py` re-exports it (`from paperless_ai.context_policy import LLM_SYSTEM_PROMPT`) so the existing `from paperless_ai.client import LLM_SYSTEM_PROMPT` in `test_client.py:12` keeps working unchanged.

`OUTPUT_RESERVE_4K`/`OUTPUT_RESERVE_8K`'s downstream use: passed as `num_output` into `indexing.get_rag_prompt_helper(...)` for whichever tier was actually selected (see below), replacing the module's current flat `RAG_NUM_OUTPUT=512` for these call sites specifically, so the truncation budget (`context_window - num_output`) matches the assumption baked into the selection thresholds.

## `AIClient` redesign — `src/paperless_ai/client.py`

Currently `__init__` eagerly builds one `self.llm` with `context_window=self.settings.llm_context_size` baked in at construction (llama_index's `Ollama` translates `context_window` to the `num_ctx` request option internally — it is not overridable per-call). This becomes a **lazy, per-tier cache of at most two Ollama LLM objects**:

- `__init__`: keep `self.settings = AIConfig()`; validate the backend and (for Ollama) the endpoint URL eagerly as today (fail fast), but don't construct the `Ollama(...)` object yet. For OpenAI-like, build the single client eagerly exactly as today (no tiering needed — remote/multi-tenant, unaffected by this feature).
- `get_llm(self, context_size: int | None = None)`: for Ollama, default `context_size` to `STANDARD_CONTEXT` if omitted, build-and-cache a `Ollama(..., context_window=context_size, ...)` per distinct `context_size` seen (dict keyed by the int), otherwise reuse the cached instance. For OpenAI-like, always return the single eager client.
- `run_llm_query(self, prompt: str, *, context_size: int, operation: str = "classify", document_id=None, chunk_count: int = 1) -> dict`: `context_size` becomes a **required** kwarg — the one invariant this whole feature depends on is "the same tier reused for every call in a job," so no silent default should let a future call site pick an inconsistent tier. Body unchanged otherwise (`serialize_llm_access()` / `_normalize_timeouts()` wrapping stays exactly as-is — do not touch the lock), except it now calls `self.get_llm(context_size)` instead of reading `self.llm`, and wraps the branch in a `try/except` purely to emit the structured log line below before re-raising.
- **`client.llm` attribute is removed** — it's ambiguous under a two-tier design (which tier would it silently mean?). Nothing outside `chat.py` reads it today, and `chat.py` is out of scope for this pass (still reads `client.llm`, which continues to exist there — see "what stays untouched" below). Since chat is deferred, **`self.llm` for the Ollama case can stay as a plain eagerly-built default (context=`STANDARD_CONTEXT`) attribute for backward compatibility with `chat.py`**, while `get_llm(context_size)` is the new API everything else uses. This avoids touching `chat.py` at all in this pass.

**Structured logging** (inside `run_llm_query`, on the existing `logger = logging.getLogger("paperless_ai.client")`): one `logger.info("AI request: %s", json.dumps(fields, default=str))` line per attempt, success or failure. For Ollama, sourced from `result.raw` — confirmed via the installed `llama_index/llms/ollama/base.py` (`ChatResponse(..., raw=response)`) and `ollama/_types.py` (the response object carries `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_duration`, all in **nanoseconds**; convert to ms for the log) that these are reachable via `result.raw.get("field_name")` (ollama's response models support dict-style access, confirmed by `response["message"]` subscript usage in the same file). Fields:

```python
{
    "document_id": document_id, "operation": operation, "model": self.settings.llm_model,
    "selected_context": context_size, "strategy": strategy,  # strategy passed through from caller's ContextSelection
    "estimated_input_tokens": estimated_input_tokens, "actual_prompt_tokens": result.raw.get("prompt_eval_count"),
    "chunk_count": chunk_count,
    "load_duration_ms": (result.raw.get("load_duration") or 0) / 1e6,
    "prompt_eval_duration_ms": (result.raw.get("prompt_eval_duration") or 0) / 1e6,
    "generation_duration_ms": (result.raw.get("eval_duration") or 0) / 1e6,
    "total_duration_ms": (result.raw.get("total_duration") or 0) / 1e6,
    "success": True,
}
```

For OpenAI-like: same shape, `actual_prompt_tokens` from `result.raw.usage.prompt_tokens` if present else `None`, all four native duration fields `None`, `total_duration_ms` from a local `time.monotonic()` span around the call (the only timing available for that backend). On exception: same shape with `"success": False, "error": f"{type(exc).__name__}: {exc}"`, native durations `None`, `total_duration_ms` from the local wall-clock span, then re-raise unchanged (no new exception swallowing).

To supply `strategy`/`estimated_input_tokens` to the log line, `run_llm_query` gains two more optional kwargs, `strategy: str | None = None` and `estimated_input_tokens: int | None = None`, passed straight through from the caller's `ContextSelection` (all `None` when not supplied, e.g. for a call site outside the batch job flow — logs just omit those fields).

## `src/paperless_ai/ai_classifier.py`

- Extract the static instructions block currently inlined in `build_prompt_without_rag`'s f-string (the paragraph before `{taxonomy_block}`) into a module-level `CLASSIFICATION_INSTRUCTIONS` constant — pure extraction, no behavior change, needed so `analyze_document()` can pass the same text into the token estimate without duplicating it.
- `build_prompt_without_rag(document, config, user=None, *, context_size: int, taxonomy_hint: str | None = None) -> str`: `context_size` required (replaces the current `context_size=config.llm_context_size` passed into `truncate_content`); `taxonomy_hint` optional — `None` computes it internally exactly as today, so this function still works standalone.
- `build_prompt_with_rag(document, config, user=None, *, context_size: int, taxonomy_hint: str | None = None, rag_excerpts: str | None = None) -> str`: same pattern; `rag_excerpts=None` computes it internally via `get_context_for_document` exactly as today.
- `get_ai_document_classification(document, user=None, output_language=None, *, context_size: int, taxonomy_hint: str | None = None, rag_excerpts: str | None = None) -> dict`: `context_size` required (confirmed by grep: its only production caller is `analysis.py:134`, so this is low-risk — only `test_ai_classifier.py`'s ~5 direct calls need a `context_size=` kwarg added). Threads the three new kwargs into whichever prompt builder it calls, and passes `context_size=context_size, operation="classify_direct", document_id=document.pk` into both `client.run_llm_query(...)` calls (the classification call and the optional localization call — same job, same tier, no re-estimation for localization).

## `src/paperless_ai_batch/analysis.py`

`analyze_document(document, user=None) -> AnalysisResult` becomes the single place `select_context(...)` runs, once per job:

```python
def analyze_document(document: Document, user: User | None = None) -> AnalysisResult:
    config = AIBatchConfig.from_settings()
    ai_config = AIConfig()
    output_language = _resolve_output_language(user, ai_config)
    content = document.suggestion_content or ""
    filename = document.filename or ""

    taxonomy_hint = format_existing_taxonomy_section(get_existing_taxonomy_names(user))
    use_rag = bool(ai_config.llm_embedding_backend)
    maybe_direct = len(content) <= config.direct_analysis_chars
    rag_excerpts = get_context_for_document(document, user) if (use_rag and maybe_direct) else ""

    selection = select_context(
        instructions=CLASSIFICATION_INSTRUCTIONS, taxonomy_hint=taxonomy_hint,
        filename=filename, content=content, rag_excerpts=rag_excerpts,
    )

    if selection.strategy == "direct":
        payload = get_ai_document_classification(
            document, user, output_language,
            context_size=selection.context_size, taxonomy_hint=taxonomy_hint,
            rag_excerpts=rag_excerpts or None,
        )
        return AnalysisResult(payload=payload, mode="direct", chunk_count=1, content_truncated=False)

    # strategy == "chunked" -- always EXTENDED_CONTEXT; config.chunk_chars now
    # defaults to extended_chunk_chars() via the settings default (see "Merging"
    # section) so no override is needed here.
    chunking_result = split_analysis_content(content, config)
    total = len(chunking_result.chunks)
    client = AIClient()
    context_size = selection.context_size

    with db_connection_released():
        chunk_results = [
            parse_ai_response(client.run_llm_query(
                _build_chunk_prompt(document, chunk_text, index, total),
                context_size=context_size, operation="classify_chunk",
                document_id=document.pk, chunk_count=total,
                strategy="chunked", estimated_input_tokens=selection.estimated_input_tokens,
            ))
            for index, chunk_text in enumerate(chunking_result.chunks, start=1)
        ]
        synthesized = client.run_llm_query(
            _build_synthesis_prompt(document, chunk_results, user),
            context_size=context_size, operation="classify_synthesis",
            document_id=document.pk, chunk_count=total,
            strategy="chunked", estimated_input_tokens=selection.estimated_input_tokens,
        )
        payload = parse_ai_response(synthesized)
        if output_language:
            payload = _localize(payload, output_language, client, context_size=context_size)

    return AnalysisResult(payload=payload, mode="chunked", chunk_count=total, content_truncated=chunking_result.content_truncated)
```

`_localize(suggestions, output_language, client, *, context_size: int)` gains the new required kwarg and passes it into its own `client.run_llm_query` call. New imports: `from paperless_ai.context_policy import select_context`; `from paperless_ai.ai_classifier import CLASSIFICATION_INSTRUCTIONS, get_context_for_document` join the existing import block.

This also removes a small pre-existing inefficiency as a side effect: today the direct branch calls `get_ai_document_classification`, which internally recomputes `format_existing_taxonomy_section`/`get_context_for_document` from scratch even though `analyze_document` could supply them — with `taxonomy_hint`/`rag_excerpts` now threaded through explicitly, that duplicate DB/vector work disappears.

## `src/paperless_ai/indexing.py`

One small, additive change: `get_rag_prompt_helper(*, chunk_size=None, context_size=None, num_output: int | None = None)` — new optional param, defaulting to the existing module constant `RAG_NUM_OUTPUT=512` when omitted, so nothing else calling this helper is affected. `ai_classifier.py`'s `build_prompt_without_rag`/`build_prompt_with_rag` (via `truncate_content`, which needs the same optional passthrough) pass `num_output=OUTPUT_RESERVE_4K if context_size == STANDARD_CONTEXT else OUTPUT_RESERVE_8K` for the tier actually selected. `truncate_content` itself also gains a passthrough `num_output` param for the same reason — everywhere it's called from `ai_classifier.py`, `context_size` is now the *selected* value, not `config.llm_context_size`.

No other changes to `indexing.py` — `embedding.py` is completely untouched.

## What stays untouched

- `paperless_ai/embedding.py` — zero changes.
- `paperless_ai/chat.py` — zero changes this pass (deferred; still uses `client.llm` at its current default tier and `config.llm_context_size` for its prompt helper).
- `AIConfig.llm_context_size` / `PAPERLESS_AI_LLM_CONTEXT_SIZE` — stays exactly as today, now understood as governing the embedding model's `num_ctx` only (generation no longer reads it).
- `AIClient.serialize_llm_access()` / `_normalize_timeouts()` — untouched; already satisfies "one Ollama request at a time."
- `chunking.py`'s paragraph-aware/overlap/cap splitting logic — untouched; only the `chunk_chars` value it's fed changes (via the settings default, not new application code).
- `AI_CHUNK_OVERLAP_CHARS`, `AI_MAX_CHUNKS`, `AI_CHUNKING_VERSION` settings — untouched.

## Recommended follow-up (not part of this change, just worth flagging)

`fingerprints.py: calculate_analysis_fingerprint` hashes `AI_BATCH_PROMPT_VERSION`/`AI_CHUNKING_VERSION` specifically so a prompt/chunking algorithm change invalidates stored `DocumentAISnapshot`s and triggers reprocessing. Since this change alters chunk boundaries (new default `AI_CHUNK_CHARS`) and prompt construction (taxonomy/RAG threading), bump the default of `AI_BATCH_PROMPT_VERSION` and/or `AI_CHUNKING_VERSION` in `settings/__init__.py` as part of this change so existing snapshots get recognized as stale rather than silently kept under the old policy.

## Tests

- **New `src/paperless_ai/tests/test_context_policy.py`**: `estimate_tokens` on known-length strings; `select_context` boundary tests around `DIRECT_4K_LIMIT`/`DIRECT_8K_LIMIT` (content sized so the estimate lands just under/over each threshold), verifying `context_size`/`strategy` flip correctly at each edge; `extended_chunk_chars() == EXTENDED_CHUNK_TARGET * CHARS_PER_TOKEN`; `JSON_SCHEMA_OVERHEAD_TOKENS` is a positive int at import.
- **`src/paperless_ai/tests/test_client.py`**: `test_get_llm_ollama` — call `client.get_llm(context_size=8192)` before asserting the constructor call; add a new test for lazy + per-tier caching (`get_llm(4096)` called twice → constructor called once; `get_llm(8192)` → constructor called again with `context_window=8192`; the two returned objects differ). Add `context_size=` to every existing `client.run_llm_query(...)` call in this file (now required). Add tests for the structured log line (success and failure cases) asserting the JSON payload's key fields. `test_get_llm_openai*`/`test_get_llm_unsupported_backend` should need no changes (still eager/fail-fast in `__init__`) — confirm they still pass.
- **`src/paperless_ai/tests/test_ai_classifier.py`**: add `context_size=` to the ~5 existing direct calls to `get_ai_document_classification`/prompt builders. Add a test that a passed-in `taxonomy_hint`/`rag_excerpts` is used verbatim, not recomputed.
- **`src/paperless_ai_batch/tests/test_analysis.py`**: add coverage for `analyze_document()`'s dispatch — a short-content doc selecting `strategy="direct"`; a long-content doc selecting `strategy="chunked"`; and the crux invariant test — capture `AIClient.run_llm_query`'s `call_args_list` across a chunked job and assert `context_size` is identical for every chunk + synthesis + localization call.
- **Settings consistency guard**: assert `settings.AI_DIRECT_ANALYSIS_CHARS == DIRECT_8K_LIMIT * CHARS_PER_TOKEN` and `settings.AI_CHUNK_CHARS == EXTENDED_CHUNK_TARGET * CHARS_PER_TOKEN` (can live in `test_context_policy.py` or a small `test_settings.py`).

## Verification

1. `cd src && uv run pytest paperless_ai/ paperless_ai_batch/ documents/tests/test_views.py documents/tests/test_api_documents.py -q` — full backend suite for touched code, matching the pattern in `NIGHTLY_AI_DEPLOYMENT.md`.
2. `uv run python manage.py check` — settings-module changes (new derived char defaults) must not break Django startup.
3. Manual smoke test against a real local Ollama instance (per the manual functional checklist already documented in `NIGHTLY_AI_DEPLOYMENT.md`): trigger `analyze_document_snapshot(<id>, already_claimed=False)` for one short document (expect `selected_context=4096, strategy=direct` in the new log line) and one long document (expect `8192, chunked`); grep the webserver log for the new `"AI request:"` lines and confirm `selected_context` is identical across every chunk/synthesis call within one document's run; use `ollama ps`/Ollama server logs to confirm the model isn't reloaded between calls within a single job, only (at most) once when a *different* document job picks the other tier.
