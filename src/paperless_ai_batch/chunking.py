from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from paperless_ai_batch.config import AIBatchConfig

_PARAGRAPH_SPLIT_RE = re.compile(r"\n\s*\n+")


@dataclass(frozen=True)
class ChunkingResult:
    chunks: list[str]
    content_truncated: bool


def _split_paragraphs(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [p.strip() for p in _PARAGRAPH_SPLIT_RE.split(normalized)]
    return [p for p in paragraphs if p]


def _hard_split(paragraph: str, chunk_chars: int) -> list[str]:
    return [
        paragraph[i : i + chunk_chars] for i in range(0, len(paragraph), chunk_chars)
    ]


def split_analysis_content(text: str, config: AIBatchConfig) -> ChunkingResult:
    """
    Deterministically splits ``text`` into ordered chunks of at most
    ``config.chunk_chars`` characters each, joined on normalized paragraph
    boundaries (blank lines). A single paragraph longer than ``chunk_chars``
    is hard-split. Every chunk after the first is prefixed with the trailing
    ``config.chunk_overlap_chars`` characters of the previous chunk so
    context carries across the boundary. Stops once ``config.max_chunks``
    chunks have been produced; ``content_truncated`` is True when source
    content remained beyond that cap.
    """
    if not text or not text.strip():
        return ChunkingResult(chunks=[], content_truncated=False)

    segments: list[str] = []
    for paragraph in _split_paragraphs(text):
        if len(paragraph) <= config.chunk_chars:
            segments.append(paragraph)
        else:
            segments.extend(_hard_split(paragraph, config.chunk_chars))

    raw_chunks: list[str] = []
    current = ""
    for segment in segments:
        candidate = f"{current}\n\n{segment}" if current else segment
        if len(candidate) <= config.chunk_chars:
            current = candidate
        else:
            if current:
                raw_chunks.append(current)
            current = segment
    if current:
        raw_chunks.append(current)

    content_truncated = len(raw_chunks) > config.max_chunks
    raw_chunks = raw_chunks[: config.max_chunks]

    chunks: list[str] = []
    previous_tail = ""
    for raw_chunk in raw_chunks:
        chunks.append(f"{previous_tail}{raw_chunk}" if previous_tail else raw_chunk)
        previous_tail = raw_chunk[-config.chunk_overlap_chars :]

    return ChunkingResult(chunks=chunks, content_truncated=content_truncated)
