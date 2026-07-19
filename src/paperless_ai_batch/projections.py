from __future__ import annotations

from typing import TYPE_CHECKING

from documents.models import CustomField
from documents.models import CustomFieldInstance

if TYPE_CHECKING:
    from paperless_ai_batch.models import DocumentAISnapshot

SHORT_SUMMARY_FIELD_NAME = "AI Short Summary"
DETAILED_SUMMARY_FIELD_NAME = "AI Detailed Summary"
GENERATED_AT_FIELD_NAME = "AI Summary Generated At"
STATUS_FIELD_NAME = "AI Summary Status"


def _get_or_create_field(
    name: str,
    data_type: CustomField.FieldDataType,
) -> CustomField:
    field, _created = CustomField.objects.get_or_create(
        name=name,
        defaults={"data_type": data_type},
    )
    return field


def _set_instance(document, field: CustomField, value_field_name: str, value) -> None:
    CustomFieldInstance.objects.update_or_create(
        document=document,
        field=field,
        defaults={value_field_name: value},
    )


def project_snapshot_to_custom_fields(snapshot: DocumentAISnapshot) -> None:
    """
    Writes a READY snapshot's summaries and status into native Paperless
    custom fields, without touching the Document row itself, so native LLM
    indexing (which includes custom-field values alongside OCR content)
    picks them up on its next run.
    """
    if snapshot.status != snapshot.Status.READY:
        return

    payload = snapshot.payload or {}
    document = snapshot.document

    short_summary_field = _get_or_create_field(
        SHORT_SUMMARY_FIELD_NAME,
        CustomField.FieldDataType.LONG_TEXT,
    )
    detailed_summary_field = _get_or_create_field(
        DETAILED_SUMMARY_FIELD_NAME,
        CustomField.FieldDataType.LONG_TEXT,
    )
    generated_at_field = _get_or_create_field(
        GENERATED_AT_FIELD_NAME,
        CustomField.FieldDataType.STRING,
    )
    status_field = _get_or_create_field(
        STATUS_FIELD_NAME,
        CustomField.FieldDataType.STRING,
    )

    _set_instance(
        document,
        short_summary_field,
        "value_long_text",
        payload.get("short_summary", ""),
    )
    _set_instance(
        document,
        detailed_summary_field,
        "value_long_text",
        payload.get("detailed_summary", ""),
    )
    _set_instance(
        document,
        generated_at_field,
        "value_text",
        snapshot.completed_at.isoformat() if snapshot.completed_at else "",
    )
    _set_instance(document, status_field, "value_text", snapshot.status)
