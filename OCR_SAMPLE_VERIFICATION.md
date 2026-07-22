# Sampled OCR Verification — design notes

## Problem

The built-in Tesseract parser (`src/paperless/parsers/tesseract.py`) decides whether a PDF already
has a usable text layer with one crude, whole-document heuristic: `is_tagged_pdf()` OR
`pdftotext`'s total output length exceeding `PDF_TEXT_MIN_LENGTH` (50 characters). A PDF produced
by an e-signature/"eForms"-style tool can have a small amount of genuine, selectable text — the
filled-in field values (names, dates, dollar amounts) — layered over an otherwise scanned/rasterized
document body. That sparse annotation text trips the same "has text" flag as a real digital-native
document, so OCR gets skipped (or short-circuited via `--skip-text`) and the actual page content is
never read. This was found and manually worked around (via `PAPERLESS_OCR_MODE=force` +
`PAPERLESS_ARCHIVE_FILE_GENERATION=always`) on a real lease document consumed by this instance.

## Design

`src/paperless_ocr_sampling/` is a new, self-contained Django app that adds a `SampledAutoDocumentParser`
— a thin subclass of `RasterisedDocumentParser` — and registers it into this fork's existing
parser-priority registry (`src/paperless/parsers/registry.py`). It only overrides the "has a usable
text layer" decision: when the inherited heuristic says yes, it rasterizes a sample of page 1, OCRs
just that sample, and checks how much of what the sample actually found is missing from the existing
`pdftotext` extraction. If more than the configured threshold is missing, it reports "no reliable
text layer," and the existing `PriorOcrFoundError` → `force_ocr` fallback already in `parse()` takes
over automatically — no new OCR-forcing logic was needed, just a more honest signal into logic that
already existed.

It's registered as a parser with `score() == 15` (between the builtin Tesseract's `10` and the
remote-OCR override's `20`), gated entirely on `PAPERLESS_OCR_SAMPLE_CHECK_ENABLED` — when unset, the
new parser is present but invisible, and behavior is byte-for-byte identical to stock.

## Upstream files touched (all additive/mechanical, chosen to minimize future merge conflicts)

- `paperless/parsers/tesseract.py`: extracted 6 inline lines into a new overridable method,
  `_has_reliable_text_layer()`. Pure extraction, zero behavior change on its own.
- `paperless/parsers/registry.py`: added one new function, `register_builtin_parser()` — lets an
  `AppConfig.ready()` register an additional builtin without triggering the entrypoint-discovery
  scan that `celery.py`'s `worker_process_init` deliberately avoids at startup. No existing lines
  changed.
- `paperless/settings/__init__.py`: one line added to `INSTALLED_APPS`.
- `pyproject.toml`: one path added to `[tool.pytest] testpaths` so the new app's tests actually run
  under CI.

Everything else — the parser subclass, the sampling/OCR logic, the comparison metric, all
configuration — lives entirely in `src/paperless_ocr_sampling/`, untouched by upstream.

An entry-points-based "true plugin" route (documented in `docs/development.md` as the
zero-source-change way to add a third-party parser) was considered and rejected: this project isn't
installed as a distribution (`pyproject.toml` has no `[build-system]` table), so
`importlib.metadata` entry points declared there would never be discovered without adding real
packaging/build steps to the Docker image — more to maintain than the `INSTALLED_APPS` line, not
less.

## New settings (all optional; feature is off by default)

- `PAPERLESS_OCR_SAMPLE_CHECK_ENABLED` (default `NO`) — master switch.
- `PAPERLESS_OCR_SAMPLE_MISSING_THRESHOLD` (default `0.10`) — max fraction of sampled OCR words
  allowed to be absent from the existing extracted text before the text layer is distrusted.
- `PAPERLESS_OCR_SAMPLE_CROP_FRACTION` (default `0.25`) — top portion of page 1 sampled. Set to
  `1.0` to sample the whole first page (higher cost, catches more).
- `PAPERLESS_OCR_SAMPLE_DPI` (default `200`) — rasterization DPI for the sample.
- `PAPERLESS_OCR_SAMPLE_MIN_WORDS` (default `5`) — below this many OCR'd words there's nothing
  meaningful to compare; fails open (trusts the existing text layer).

## Known limitations

- Only page 1 (and only the top `crop_fraction` of it, by default) is sampled. Deceptive
  sparse-overlay content concentrated lower on page 1, or only present on later pages, won't be
  caught. `crop_fraction=1.0` widens the check to the whole first page at higher per-document cost;
  a true fix would sample multiple pages.
- Every PDF that reaches this check (mode `auto`, existing heuristic says "has text") pays one small
  rasterize + `tesseract` CLI pass before the normal fast-path skip. This only applies to documents
  that would otherwise skip OCR entirely, not documents already getting full OCR.

## Comparison metric — why not rapidfuzz

`rapidfuzz` (already a pinned dependency, used elsewhere in this codebase for fuzzy text matching)
was tried first via `partial_ratio`/`token_set_ratio`, but both are designed to score *highly* when
one string is a subset of the other — exactly the case that needs to be flagged here, since sparse
form-field text genuinely is a subset of the real page content. That would have made the eForms case
score as a *good match* and never trigger. The actual check needed is recall — how much of what the
OCR sample found is missing from the existing text — implemented as plain normalized word-set
overlap instead.
