from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import F
from django.db.models import Q
from django.utils import timezone

from documents.models import Document
from paperless_ai_batch.models import DocumentAISnapshot

if TYPE_CHECKING:
    from paperless_ai_batch.config import AIBatchConfig


def claim_next_document(config: AIBatchConfig) -> Document | None:
    """
    Atomically selects and marks PROCESSING the next document to analyze:
    root documents (not versions) with no snapshot at all are claimed first;
    otherwise the oldest STALE, PENDING, or retryable FAILED snapshot
    (attempts < config.max_attempts) is claimed. Returns the claimed
    Document, or None when there is no eligible work.
    """
    with transaction.atomic():
        unanalyzed_document = (
            Document.objects.filter(
                root_document__isnull=True,
                ai_snapshot__isnull=True,
            )
            .order_by("id")
            .select_for_update(skip_locked=True, of=("self",))
            .first()
        )
        if unanalyzed_document is not None:
            DocumentAISnapshot.objects.create(
                document=unanalyzed_document,
                status=DocumentAISnapshot.Status.PROCESSING,
                attempts=1,
                started_at=timezone.now(),
            )
            return unanalyzed_document

        snapshot = (
            DocumentAISnapshot.objects.select_related("document")
            .filter(
                Q(status=DocumentAISnapshot.Status.STALE)
                | Q(status=DocumentAISnapshot.Status.PENDING)
                | Q(
                    status=DocumentAISnapshot.Status.FAILED,
                    attempts__lt=config.max_attempts,
                ),
            )
            .order_by("updated_at")
            .select_for_update(skip_locked=True)
            .first()
        )
        if snapshot is None:
            return None

        DocumentAISnapshot.objects.filter(pk=snapshot.pk).update(
            status=DocumentAISnapshot.Status.PROCESSING,
            attempts=F("attempts") + 1,
            started_at=timezone.now(),
        )
        return snapshot.document
