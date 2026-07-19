from __future__ import annotations

from typing import TYPE_CHECKING

from documents.caching import get_llm_suggestion_cache
from documents.caching import set_llm_suggestions_cache
from paperless_ai.matching import extract_unmatched_names
from paperless_ai.matching import match_correspondents_by_name
from paperless_ai.matching import match_document_types_by_name
from paperless_ai.matching import match_storage_paths_by_name
from paperless_ai.matching import match_tags_by_name
from paperless_ai_batch.config import AIBatchConfig
from paperless_ai_batch.models import DocumentAISnapshot
from paperless_ai_batch.snapshots import public_status
from paperless_ai_batch.snapshots import resolve_snapshot
from paperless_ai_batch.tasks import analyze_document_snapshot

if TYPE_CHECKING:
    from django.contrib.auth.models import User

    from documents.models import Document
    from paperless_ai_batch.snapshots import SnapshotResolution

_STATUS_MESSAGES = {
    DocumentAISnapshot.Status.PENDING: "Queued for tonight's AI analysis.",
    DocumentAISnapshot.Status.PROCESSING: "AI analysis is currently running.",
    DocumentAISnapshot.Status.STALE: (
        "The saved AI analysis is outdated and will be refreshed."
    ),
    DocumentAISnapshot.Status.FAILED: (
        "The last AI analysis attempt failed; it will be retried."
    ),
}


def _cache_backend_key(snapshot: DocumentAISnapshot) -> str:
    return (
        f"{snapshot.backend}:{snapshot.output_language}"
        if snapshot.output_language
        else snapshot.backend
    )


def _status_response(resolution: SnapshotResolution) -> dict:
    status = public_status(resolution)
    snapshot = resolution.snapshot
    return {
        "analysis_status": status,
        "is_cached": False,
        "generated_at": (
            snapshot.completed_at.isoformat()
            if snapshot and snapshot.completed_at
            else None
        ),
        "message": _STATUS_MESSAGES.get(status, ""),
        "title": None,
        "short_summary": "",
        "detailed_summary": "",
        "tags": [],
        "suggested_tags": [],
        "correspondents": [],
        "suggested_correspondents": [],
        "document_types": [],
        "suggested_document_types": [],
        "storage_paths": [],
        "suggested_storage_paths": [],
        "dates": [],
    }


def _matched_response(
    snapshot: DocumentAISnapshot,
    user: User | None,
) -> dict:
    payload = snapshot.payload or {}
    matched_tags = match_tags_by_name(payload.get("tags", []), user)
    matched_correspondents = match_correspondents_by_name(
        payload.get("correspondents", []),
        user,
    )
    matched_types = match_document_types_by_name(
        payload.get("document_types", []),
        user,
    )
    matched_paths = match_storage_paths_by_name(
        payload.get("storage_paths", []),
        user,
    )

    return {
        "analysis_status": DocumentAISnapshot.Status.READY,
        "is_cached": True,
        "generated_at": (
            snapshot.completed_at.isoformat() if snapshot.completed_at else None
        ),
        "message": "",
        "title": payload.get("title"),
        "short_summary": payload.get("short_summary", ""),
        "detailed_summary": payload.get("detailed_summary", ""),
        "tags": [t.id for t in matched_tags],
        "suggested_tags": extract_unmatched_names(
            payload.get("tags", []),
            matched_tags,
        ),
        "correspondents": [c.id for c in matched_correspondents],
        "suggested_correspondents": extract_unmatched_names(
            payload.get("correspondents", []),
            matched_correspondents,
        ),
        "document_types": [d.id for d in matched_types],
        "suggested_document_types": extract_unmatched_names(
            payload.get("document_types", []),
            matched_types,
        ),
        "storage_paths": [s.id for s in matched_paths],
        "suggested_storage_paths": extract_unmatched_names(
            payload.get("storage_paths", []),
            matched_paths,
        ),
        "dates": payload.get("dates", []),
    }


def _ready_response(
    document: Document,
    snapshot: DocumentAISnapshot,
    user: User | None,
) -> dict:
    cache_backend = _cache_backend_key(snapshot)
    cached = get_llm_suggestion_cache(document.pk, backend=cache_backend)
    if cached:
        return cached.suggestions

    resp_data = _matched_response(snapshot, user)
    set_llm_suggestions_cache(document.pk, resp_data, backend=cache_backend)
    return resp_data


def resolve_ai_suggestions(
    document: Document,
    user: User | None,
    *,
    refresh: bool = False,
) -> dict:
    """
    Returns Suggest-panel data for a document: a fast matched response built
    from a durable, still-valid AI snapshot when one exists (never touching
    the AI backend); a status-only response when none is available and live
    fallback is disabled; or a freshly generated, persisted, and projected
    result when refresh is explicitly requested or live fallback is enabled.
    """
    config = AIBatchConfig.from_settings()
    resolution = resolve_snapshot(document, config)

    if refresh:
        analyze_document_snapshot(document.id, already_claimed=False)
        resolution = resolve_snapshot(document, config)
    elif resolution.status != DocumentAISnapshot.Status.READY:
        if not config.live_suggestions:
            return _status_response(resolution)
        analyze_document_snapshot(document.id, already_claimed=False)
        resolution = resolve_snapshot(document, config)

    if resolution.status != DocumentAISnapshot.Status.READY:
        return _status_response(resolution)

    return _ready_response(document, resolution.snapshot, user)
