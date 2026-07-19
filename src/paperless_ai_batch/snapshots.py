from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from typing import NamedTuple

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from documents.caching import invalidate_llm_suggestions_cache
from paperless.config import AIConfig
from paperless_ai_batch.fingerprints import calculate_analysis_fingerprint
from paperless_ai_batch.fingerprints import calculate_source_fingerprint
from paperless_ai_batch.models import DocumentAISnapshot

if TYPE_CHECKING:
    from documents.models import Document
    from paperless_ai_batch.config import AIBatchConfig

logger = logging.getLogger("paperless_ai_batch.snapshots")

_MAX_STORED_ERROR_LENGTH = 4000


class SnapshotResolution(NamedTuple):
    snapshot: DocumentAISnapshot | None
    status: str


def public_status(resolution: SnapshotResolution) -> str:
    """
    Maps the internal "missing" resolution (no snapshot row exists yet) to
    PENDING, so API responses only ever expose the five documented lifecycle
    states: pending, processing, ready, stale, failed.
    """
    if resolution.status == "missing":
        return DocumentAISnapshot.Status.PENDING
    return resolution.status


def _sanitize_error(error: BaseException | str) -> str:
    """
    Reduces an exception/message to a bounded, log-safe string. Never includes
    document content -- callers must only pass exception messages, not raw
    OCR text.
    """
    message = str(error).strip()
    if len(message) > _MAX_STORED_ERROR_LENGTH:
        message = message[:_MAX_STORED_ERROR_LENGTH] + "..."
    return message


def resolve_snapshot(
    document: Document,
    config: AIBatchConfig,
) -> SnapshotResolution:
    """
    Looks up the document's snapshot and determines whether a READY snapshot
    is still valid, atomically flipping it to STALE if the document content
    or the active model/prompt/schema configuration has changed since it was
    generated.
    """
    # Query directly rather than via document.ai_snapshot: the reverse
    # one-to-one accessor caches on the Document instance, which would miss
    # a snapshot created elsewhere (e.g. by a refresh) between two calls
    # against the same in-memory document object.
    snapshot = DocumentAISnapshot.objects.filter(document=document).first()
    if snapshot is None:
        return SnapshotResolution(None, "missing")

    if snapshot.status != DocumentAISnapshot.Status.READY:
        return SnapshotResolution(snapshot, snapshot.status)

    ai_config = AIConfig()
    current_source_fingerprint = calculate_source_fingerprint(document)
    current_analysis_fingerprint = calculate_analysis_fingerprint(
        document,
        config,
        backend=ai_config.llm_backend or "",
        model=ai_config.llm_model or "",
    )

    if (
        snapshot.source_fingerprint == current_source_fingerprint
        and snapshot.analysis_fingerprint == current_analysis_fingerprint
    ):
        return SnapshotResolution(snapshot, DocumentAISnapshot.Status.READY)

    with transaction.atomic():
        rows_updated = DocumentAISnapshot.objects.filter(
            pk=snapshot.pk,
            status=DocumentAISnapshot.Status.READY,
        ).update(status=DocumentAISnapshot.Status.STALE, updated_at=timezone.now())

    if rows_updated:
        snapshot.status = DocumentAISnapshot.Status.STALE
    else:
        # Lost a race with a concurrent writer; reflect whatever it left behind.
        snapshot.refresh_from_db()

    return SnapshotResolution(snapshot, snapshot.status)


def begin_snapshot_attempt(
    document: Document,
    config: AIBatchConfig,
) -> DocumentAISnapshot:
    """
    Creates the snapshot row if needed, marks it PROCESSING, and increments
    its attempt counter. Idempotent to call multiple times; each call counts
    as one attempt.
    """
    snapshot, _created = DocumentAISnapshot.objects.get_or_create(document=document)
    DocumentAISnapshot.objects.filter(pk=snapshot.pk).update(
        status=DocumentAISnapshot.Status.PROCESSING,
        attempts=F("attempts") + 1,
        started_at=timezone.now(),
    )
    snapshot.refresh_from_db()
    return snapshot


def save_ready_snapshot(
    snapshot: DocumentAISnapshot,
    *,
    payload: dict,
    backend: str,
    model: str,
    prompt_version: int,
    output_language: str,
    source_fingerprint: str,
    analysis_fingerprint: str,
) -> DocumentAISnapshot:
    """
    Persists a successful analysis result, replacing any prior payload and
    clearing error state, then invalidates the native LLM suggestions cache
    so the next Suggest request picks up the new result instead of a stale
    cached one.
    """
    now = timezone.now()
    DocumentAISnapshot.objects.filter(pk=snapshot.pk).update(
        status=DocumentAISnapshot.Status.READY,
        payload=payload,
        backend=backend,
        model=model,
        prompt_version=prompt_version,
        output_language=output_language,
        source_fingerprint=source_fingerprint,
        analysis_fingerprint=analysis_fingerprint,
        last_error="",
        completed_at=now,
        updated_at=now,
    )
    snapshot.refresh_from_db()
    invalidate_llm_suggestions_cache(snapshot.document_id)
    return snapshot


def save_failed_snapshot(
    snapshot: DocumentAISnapshot,
    *,
    error: BaseException | str,
) -> DocumentAISnapshot:
    """
    Records a failed attempt without touching any previously stored payload,
    so a document that once had a ready analysis keeps serving it while
    retries continue in the background.
    """
    DocumentAISnapshot.objects.filter(pk=snapshot.pk).update(
        status=DocumentAISnapshot.Status.FAILED,
        last_error=_sanitize_error(error),
        updated_at=timezone.now(),
    )
    snapshot.refresh_from_db()
    return snapshot
