# Nightly AI Snapshots — Build, Test, and Deploy Guidance

This is a custom fork of `paperless-ngx/paperless-ngx`, pinned to tag
`v3.0.0-beta.rc2` (commit `f2e33045768682543603cbea3dcd49ce79b3d808`), branch
`custom/v3.0.0-beta.rc2`. It adds a durable, overnight AI analysis layer on
top of Paperless's native Ollama/OpenAI-like AI integration:

- A new Django app, `src/paperless_ai_batch/`, that stores one durable
  `DocumentAISnapshot` per document (summaries + classification metadata,
  fingerprinted for staleness detection) and runs a bounded nightly Celery
  Beat job that analyzes documents one at a time until a configured cutoff.
- Small patches to native Paperless files: `paperless_ai/base_model.py` and
  `paperless_ai/ai_classifier.py` (added `short_summary`/`detailed_summary`
  fields), `documents/views.py` (Suggest endpoint now serves the durable
  snapshot instead of calling the LLM live; new `ai_summary` endpoint),
  `paperless/settings/__init__.py` and `paperless/settings/custom.py` (new
  settings + Celery Beat schedule entry).
- Frontend additions: the Suggest dropdown shows the saved summary and a
  "Generate fresh analysis" button; document chat gains a "Show saved
  summary" quick action that never calls the LLM.

This document only covers **building, testing, and validating the image
locally**. Publishing to a registry and pointing a live Compose stack at the
new image are deliberately left as manual, operator-driven steps — see
"What this guidance does not cover" at the end.

## New settings

All are optional; defaults match the behavior described in the project's
design notes. They only take effect once the existing native AI settings
(`PAPERLESS_AI_ENABLED`, `PAPERLESS_AI_LLM_BACKEND`, `PAPERLESS_AI_LLM_MODEL`,
`PAPERLESS_AI_LLM_ENDPOINT`, etc.) are already configured — this fork does
not change how Paperless connects to Ollama/OpenAI-like backends.

| Variable | Default | Purpose |
|---|---|---|
| `PAPERLESS_AI_BATCH_TASK_CRON` | `5 0 * * *` | Celery Beat schedule for the nightly coordinator. `disable` turns it off. |
| `PAPERLESS_AI_BATCH_STOP_HOUR` | `5` | Local hour (0-23) the nightly batch stops claiming new documents. |
| `PAPERLESS_AI_BATCH_STOP_MINUTE` | `10` | Local minute (0-59) of the cutoff. |
| `PAPERLESS_AI_BATCH_MAX_ATTEMPTS` | `3` | Max attempts before a failed document stops being retried automatically. |
| `PAPERLESS_AI_BATCH_LIVE_SUGGESTIONS` | `NO` | If `YES`, the Suggest endpoint falls back to a live LLM call when no valid snapshot exists, instead of returning a pending status. |
| `PAPERLESS_AI_BATCH_PROMPT_VERSION` | `1` | Bump to force all snapshots stale after a prompt change. |
| `PAPERLESS_AI_BATCH_SCHEMA_VERSION` | `1` | Bump to force all snapshots stale after a structured-output schema change. |
| `PAPERLESS_AI_DIRECT_ANALYSIS_CHARS` | `10000` | Documents at or under this many characters are analyzed in one LLM call. |
| `PAPERLESS_AI_CHUNK_CHARS` | `7000` | Target chunk size for longer documents. |
| `PAPERLESS_AI_CHUNK_OVERLAP_CHARS` | `400` | Overlap carried from the end of one chunk into the next. |
| `PAPERLESS_AI_MAX_CHUNKS` | `20` | Hard cap on chunks analyzed per document. |
| `PAPERLESS_AI_CHUNKING_VERSION` | `1` | Bump to force all snapshots stale after a chunking-algorithm change. |
| `PAPERLESS_LLM_INDEX_TASK_CRON` | `30 5 * * *` (moved from `10 2 * * *`) | Native LLM index rebuild now runs after the AI batch's cutoff by default. |

## Operational tuning (production-observed)

The settings below aren't introduced by this fork, but running the nightly
batch and the native LLM index rebuild against the same local Ollama
instance surfaces real interaction effects worth tuning for from the start.

- **`PAPERLESS_AI_LLM_REQUEST_TIMEOUT`: use `700`, not the native default of
  `300`.** This governs both the generation and embedding clients (see
  `paperless/config.py`). Measured per-call generation time on modest local
  hardware (CPU/iGPU, small models) was 180–300s even for short documents;
  a cold model load or a longer document can exceed a 300s budget and the
  call fails outright. `CELERY_TASK_TIME_LIMIT` (from
  `PAPERLESS_WORKER_TIMEOUT`, default 1800s, often raised to 3600s for this
  workload) comfortably accommodates 700s.
- **If your generation and embedding models are served by the same Ollama
  instance, set `OLLAMA_MAX_LOADED_MODELS >= 2`** (Ollama server env, not a
  Paperless setting — e.g. a systemd drop-in or the container's env for
  `ollama serve`). With the default of `1`, the nightly batch's generation
  calls evict the embedding model, so the next scheduled
  `PAPERLESS_LLM_INDEX_TASK_CRON` run pays a full cold-load on top of its
  own embedding work and risks tripping the request timeout above — this
  was observed in production as a real `ReadTimeout` failure on the index
  rebuild task. Confirm both models can be resident at once with
  `ollama ps` after warming each.
- **Set a longer `OLLAMA_KEEP_ALIVE`** (server env, e.g. `15m`+) and/or pass
  an explicit `keep_alive` per client — this fork's embedding client now
  requests `keep_alive="1h"` (see `paperless_ai/embedding.py`) so it
  survives idle gaps between the batch's generation-only activity and the
  next index rebuild, provided `OLLAMA_MAX_LOADED_MODELS` above doesn't
  force it out anyway.
- **Optional throughput/memory levers**: `OLLAMA_FLASH_ATTENTION=1` and
  `OLLAMA_KV_CACHE_TYPE=q8_0` (server env) reduce per-model memory
  footprint, which makes running multiple resident models more comfortable
  on constrained hardware. Verify these are actually accepted by your
  Ollama version and backend (`ollama --version`; check `ollama serve
  --help` lists both flags) and test before relying on them — GPU/backend
  support for flash attention varies.
- **Ollama's automatic prompt-prefix cache reuse is not a config toggle** —
  it happens for free across sequential requests to the same loaded model
  as long as the model isn't evicted between calls and the requests share
  a literal token prefix (which is why prompts in this fork put static
  instructions before variable document content). In practice, run-to-run
  variance in *generated* output length dominates wall time far more than
  cold-vs-warm model state does — don't expect a dramatic, consistent
  speedup from keep-alive tuning alone; its main value is avoiding the
  forced-eviction timeout failure mode described above, not raw speed.

## Backend validation

From the repository root, with `uv` installed:

```bash
uv sync --group dev
cd src
uv run pytest paperless_ai_batch/ paperless_ai/ documents/tests/test_views.py documents/tests/test_api_documents.py -q
```

The new app has no dedicated test files of its own in this contract (test
authorship was intentionally out of scope for the implementation contract
this fork was built from); the commands above run the *existing* Paperless
test suites that exercise the touched code (`paperless_ai`, the AI
suggestions/summary endpoints in `documents/tests/test_views.py`). A full
regression run is `uv run pytest` from `src/`, but note this environment
also needs `convert`, `gs`, `tesseract`, barcode libraries, and NLTK data for
the full suite to be green — those gaps are pre-existing and unrelated to
this fork.

Django checks and migrations:

```bash
uv run python manage.py check
uv run python manage.py migrate
```

## Frontend validation

The Docker build compiles the frontend itself (the `compile-frontend` stage
in `Dockerfile` runs `pnpm install` and `ng build --configuration
production`), so a local Node toolchain is not required to build the image.
For faster local iteration:

```bash
cd src-ui
corepack enable
pnpm install
pnpm ng lint
pnpm ng test
pnpm ng build --configuration production
```

## Building the image

From the repository root:

```bash
docker build \
  --build-arg PNGX_TAG_VERSION=custom-ai \
  --tag paperless-ngx-ai:v3.0.0-custom.1 \
  .
```

Confirm it built and starts:

```bash
docker image inspect paperless-ngx-ai:v3.0.0-custom.1
docker run --rm paperless-ngx-ai:v3.0.0-custom.1 python manage.py check
```

## Manual functional checklist (disposable stack)

Use `docker/compose/docker-compose.sqlite.yml` as a base for a **disposable**
stack — separate volumes and a different host port from any real deployment.
Point its `webserver` service at `paperless-ngx-ai:v3.0.0-custom.1` and set
the native AI env vars (`PAPERLESS_AI_ENABLED=true`,
`PAPERLESS_AI_LLM_BACKEND=ollama`, etc.) plus, while validating, keep the
nightly schedule disabled so triggering is manual and predictable:

```
PAPERLESS_AI_BATCH_TASK_CRON=disable
```

Then walk through:

1. `docker compose up` — migrations apply cleanly, including
   `paperless_ai_batch.0001_initial` (creates the `DocumentAISnapshot` table).
2. Django admin (`/admin/paperless_ai_batch/documentaisnapshot/`) loads and
   lists snapshots with status/attempts/backend/model columns; payload and
   fingerprint fields are read-only.
3. Upload or select a document, then manually trigger analysis instead of
   waiting for the nightly schedule:
   ```bash
   docker compose exec webserver python manage.py shell -c "
   from paperless_ai_batch.tasks import analyze_document_snapshot
   analyze_document_snapshot(<document_id>, already_claimed=False)
   "
   ```
   Confirm the snapshot's status becomes `ready` and that `AI Short Summary`,
   `AI Detailed Summary`, `AI Summary Generated At`, and `AI Summary Status`
   custom fields appear on the document.
4. `GET /api/documents/<id>/ai_suggestions/` on a document with no snapshot
   returns `analysis_status: "pending"` without calling the LLM (check
   Ollama/LLM backend logs show no new request). After step 3, the same
   request returns `analysis_status: "ready"` with matched
   tags/correspondents/types and the summaries, served without a new LLM
   call (repeat the request and confirm no additional backend traffic).
5. `GET /api/documents/<id>/ai_suggestions/?refresh=true` triggers a new LLM
   call and returns a fresh `ready` response.
6. `GET /api/documents/<id>/ai_summary/` returns the saved `detailed_summary`
   for a ready document, and `analysis_status: "pending"` with empty summary
   text for one that hasn't been analyzed.
7. In the UI: the Suggest dropdown shows the summary, generation time, and a
   working "Generate fresh analysis" button; document chat's "Show saved
   summary" button appends the saved summary without hitting the streaming
   chat endpoint (check network tab / Ollama logs).
8. Edit the document's content (e.g. reprocess it or change extracted text)
   and repeat step 4 — the snapshot flips to `stale`, and the UI shows the
   outdated indicator while still displaying the last-known summary.
9. Restart the stack (`docker compose restart webserver` — the `sqlite`
   Compose file runs the webserver, Celery worker, and Beat as s6-overlay
   services inside the single `webserver` container) and confirm the
   snapshot and custom field values are unchanged — they live in the
   database/volumes, not in Redis or in-memory state.
10. Re-enable the schedule (`PAPERLESS_AI_BATCH_TASK_CRON=5 0 * * *`),
    restart, and confirm Beat picks up `Generate AI document snapshots` and
    `Rebuild LLM index` at their configured times
    (`docker compose logs webserver | grep -i beat` or
    `docker compose exec webserver celery -A paperless inspect scheduled`).

## Known pitfall: `select_for_update()` and nullable reverse relations

`paperless_ai_batch/selection.py`'s `claim_next_document` originally locked
rows with plain `select_for_update(skip_locked=True)` over a queryset
filtered on `ai_snapshot__isnull=True` (a reverse OneToOne lookup, which
Django implements as a `LEFT OUTER JOIN`). PostgreSQL rejects `FOR UPDATE`
on the nullable side of an outer join
(`psycopg.errors.FeatureNotSupported`), so this crashed
`run_nightly_ai_batch` immediately on every scheduled run — it never got
past claiming the first document. SQLite doesn't enforce this restriction,
so the project's default (SQLite) test suite couldn't catch it; it only
surfaced against a real Postgres backend. Fixed by scoping the lock to the
base table: `select_for_update(skip_locked=True, of=("self",))`. If you
add more locked queries here, watch for the same pattern — any `isnull`
filter across a relation, combined with `select_for_update()` without
`of=`, is at risk on Postgres.

## Rollback

This fork's database footprint is one new table
(`paperless_ai_batch_documentaisnapshot`) plus additive custom fields and
custom-field-instances — it does not modify any existing Paperless table.
Reverting the `webserver`/`worker`/`beat` image tags back to an unmodified
Paperless image of the same schema generation is low-risk (the extra table
is simply unused), but always test that in staging first, and keep a
database dump before any live upgrade regardless.

## What this guidance does not cover

- Tagging and pushing the built image to a registry (e.g. GHCR).
- Editing your live `docker-compose.yml`/`docker-compose.env` to point at
  the new image.
- Running the nightly batch against real production documents.

Those remain deliberate, manual steps for the operator to take after
validating the image as above.
