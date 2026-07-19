from __future__ import annotations

import dataclasses

from django.conf import settings

from paperless.config import AIConfig


@dataclasses.dataclass(frozen=True)
class AIBatchConfig:
    """
    Immutable snapshot of the nightly AI batch runtime configuration, resolved
    once from Django settings at the point of use.
    """

    stop_hour: int
    stop_minute: int
    max_attempts: int
    live_suggestions: bool
    prompt_version: int
    schema_version: int
    output_language: str

    direct_analysis_chars: int
    chunk_chars: int
    chunk_overlap_chars: int
    max_chunks: int
    chunking_version: int

    @classmethod
    def from_settings(cls) -> AIBatchConfig:
        ai_config = AIConfig()
        return cls(
            stop_hour=settings.AI_BATCH_STOP_HOUR,
            stop_minute=settings.AI_BATCH_STOP_MINUTE,
            max_attempts=settings.AI_BATCH_MAX_ATTEMPTS,
            live_suggestions=settings.AI_BATCH_LIVE_SUGGESTIONS,
            prompt_version=settings.AI_BATCH_PROMPT_VERSION,
            schema_version=settings.AI_BATCH_SCHEMA_VERSION,
            output_language=ai_config.llm_output_language or settings.LANGUAGE_CODE,
            direct_analysis_chars=settings.AI_DIRECT_ANALYSIS_CHARS,
            chunk_chars=settings.AI_CHUNK_CHARS,
            chunk_overlap_chars=settings.AI_CHUNK_OVERLAP_CHARS,
            max_chunks=settings.AI_MAX_CHUNKS,
            chunking_version=settings.AI_CHUNKING_VERSION,
        )
