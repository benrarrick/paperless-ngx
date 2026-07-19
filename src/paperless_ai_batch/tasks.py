from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone

from documents.models import Document
from paperless.config import AIConfig
from paperless_ai_batch.analysis import analyze_document
from paperless_ai_batch.config import AIBatchConfig
from paperless_ai_batch.fingerprints import calculate_analysis_fingerprint
from paperless_ai_batch.fingerprints import calculate_source_fingerprint
from paperless_ai_batch.models import DocumentAISnapshot
from paperless_ai_batch.projections import project_snapshot_to_custom_fields
from paperless_ai_batch.selection import claim_next_document
from paperless_ai_batch.snapshots import begin_snapshot_attempt
from paperless_ai_batch.snapshots import save_failed_snapshot
from paperless_ai_batch.snapshots import save_ready_snapshot

logger = logging.getLogger("paperless_ai_batch.tasks")


@shared_task
def analyze_document_snapshot(
    document_id: int,
    *,
    already_claimed: bool = False,
) -> None:
    """
    Analyzes one document and persists the outcome. If ``already_claimed`` is
    False, this starts its own attempt (used for live/refresh requests);
    otherwise the snapshot is expected to already be PROCESSING (used by the
    nightly coordinator, which claims work before dispatching here). Never
    logs document content -- only exception messages.
    """
    try:
        document = Document.objects.get(pk=document_id)
    except Document.DoesNotExist:
        logger.warning("Skipping AI analysis for missing document %s", document_id)
        return

    config = AIBatchConfig.from_settings()
    snapshot = (
        document.ai_snapshot
        if already_claimed
        else begin_snapshot_attempt(document, config)
    )

    source_fingerprint_before = calculate_source_fingerprint(document)

    try:
        result = analyze_document(document)
    except Exception as exc:
        logger.warning("AI analysis failed for document %s: %s", document_id, exc)
        save_failed_snapshot(snapshot, error=exc)
        return

    document.refresh_from_db()
    if calculate_source_fingerprint(document) != source_fingerprint_before:
        logger.info(
            "Document %s changed during AI analysis; marking snapshot stale "
            "instead of saving a result generated from stale content",
            document_id,
        )
        DocumentAISnapshot.objects.filter(pk=snapshot.pk).update(
            status=DocumentAISnapshot.Status.STALE,
            updated_at=timezone.now(),
        )
        return

    ai_config = AIConfig()
    analysis_fingerprint = calculate_analysis_fingerprint(
        document,
        config,
        backend=ai_config.llm_backend or "",
        model=ai_config.llm_model or "",
    )
    saved_snapshot = save_ready_snapshot(
        snapshot,
        payload=result.payload,
        backend=ai_config.llm_backend or "",
        model=ai_config.llm_model or "",
        prompt_version=config.prompt_version,
        output_language=config.output_language,
        source_fingerprint=source_fingerprint_before,
        analysis_fingerprint=analysis_fingerprint,
    )
    project_snapshot_to_custom_fields(saved_snapshot)


def _tonights_cutoff(config: AIBatchConfig):
    now = timezone.localtime()
    return now.replace(
        hour=config.stop_hour,
        minute=config.stop_minute,
        second=0,
        microsecond=0,
    )


@shared_task
def run_nightly_ai_batch() -> None:
    """
    Claims and analyzes one document at a time until there is no eligible
    work left or the configured local cutoff time is reached. A single
    document's failure is recorded on its own snapshot and does not stop the
    batch from claiming the next eligible document.
    """
    config = AIBatchConfig.from_settings()
    cutoff = _tonights_cutoff(config)

    while timezone.localtime() < cutoff:
        document = claim_next_document(config)
        if document is None:
            break
        try:
            analyze_document_snapshot(document.id, already_claimed=True)
        except Exception:
            logger.exception(
                "AI analysis task raised unexpectedly for document %s",
                document.id,
            )
