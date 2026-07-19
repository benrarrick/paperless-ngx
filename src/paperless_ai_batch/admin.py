from django.contrib import admin

from paperless_ai_batch.models import DocumentAISnapshot


class DocumentAISnapshotAdmin(admin.ModelAdmin):
    list_display = (
        "document",
        "status",
        "attempts",
        "backend",
        "model",
        "prompt_version",
        "completed_at",
    )
    list_filter = ("status",)
    search_fields = ("document__title", "document__id")
    readonly_fields = (
        "document",
        "source_fingerprint",
        "analysis_fingerprint",
        "payload",
        "attempts",
        "last_error",
        "created_at",
        "updated_at",
        "started_at",
        "completed_at",
    )


admin.site.register(DocumentAISnapshot, DocumentAISnapshotAdmin)
