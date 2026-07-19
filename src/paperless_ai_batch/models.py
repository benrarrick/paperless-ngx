from django.db import models
from django.utils.translation import gettext_lazy as _

from documents.models import Document


class DocumentAISnapshot(models.Model):
    """
    Durable, one-per-document record of the nightly AI analysis result.

    State transitions:
        PENDING -> PROCESSING -> READY
        PENDING -> PROCESSING -> FAILED (retried while attempts < max_attempts)
        READY -> STALE (fingerprint mismatch detected on read)
        STALE -> PROCESSING -> READY
    """

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        PROCESSING = "processing", _("Processing")
        READY = "ready", _("Ready")
        STALE = "stale", _("Stale")
        FAILED = "failed", _("Failed")

    document = models.OneToOneField(
        Document,
        on_delete=models.CASCADE,
        related_name="ai_snapshot",
        verbose_name=_("document"),
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name=_("status"),
        db_index=True,
    )

    source_fingerprint = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name=_("source fingerprint"),
        help_text=_(
            "SHA-256 hash of the document content this analysis was run against",
        ),
    )
    analysis_fingerprint = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name=_("analysis fingerprint"),
        help_text=_(
            "SHA-256 hash of the source content plus backend/model/prompt/schema/"
            "chunking configuration used to produce this analysis",
        ),
    )

    backend = models.CharField(max_length=100, blank=True, default="")
    model = models.CharField(max_length=200, blank=True, default="")
    prompt_version = models.PositiveIntegerField(default=1)
    output_language = models.CharField(max_length=20, blank=True, default="")

    payload = models.JSONField(
        null=True,
        blank=True,
        verbose_name=_("payload"),
        help_text=_(
            "Structured analysis result: summaries and classification metadata",
        ),
    )

    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("document AI snapshot")
        verbose_name_plural = _("document AI snapshots")
        indexes = [
            models.Index(fields=["status", "updated_at"]),
            models.Index(fields=["document", "analysis_fingerprint"]),
        ]

    def __str__(self) -> str:
        return f"AI snapshot for document {self.document_id} ({self.status})"
