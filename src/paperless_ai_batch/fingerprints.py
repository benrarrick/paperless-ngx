from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from documents.models import Document
    from paperless_ai_batch.config import AIBatchConfig

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_analysis_text(text: str | None) -> str:
    """
    Collapses all whitespace runs to a single space and strips the ends, so
    fingerprints are stable across insignificant OCR whitespace changes.
    """
    if not text:
        return ""
    return _WHITESPACE_RE.sub(" ", text).strip()


def calculate_source_fingerprint(document: Document) -> str:
    """
    SHA-256 of the normalized effective content plus identity/checksum fields,
    so any change to the document's text or underlying file is detected.
    """
    content = normalize_analysis_text(document.suggestion_content)
    parts = [
        content,
        document.filename or "",
        document.checksum or "",
        document.archive_checksum or "",
    ]
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8"))
    return digest.hexdigest()


def calculate_analysis_fingerprint(
    document: Document,
    config: AIBatchConfig,
    backend: str,
    model: str,
) -> str:
    """
    SHA-256 of the source fingerprint plus every configuration value that
    changes the shape or content of the generated analysis. Any change here
    invalidates previously stored snapshots.
    """
    source_fingerprint = calculate_source_fingerprint(document)
    parts = [
        source_fingerprint,
        backend or "",
        model or "",
        config.output_language or "",
        str(config.prompt_version),
        str(config.schema_version),
        str(config.chunking_version),
    ]
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8"))
    return digest.hexdigest()
