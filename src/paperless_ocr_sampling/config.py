from __future__ import annotations

import dataclasses

from paperless.settings.parsers import get_bool_from_env
from paperless.settings.parsers import get_float_from_env
from paperless.settings.parsers import get_int_from_env


@dataclasses.dataclass(frozen=True)
class OcrSamplingConfig:
    enabled: bool
    missing_threshold: float
    crop_fraction: float
    dpi: int
    min_words: int


def get_ocr_sampling_config() -> OcrSamplingConfig:
    """
    Read the sampled-OCR-verification config fresh from the environment.

    Not cached at import time (mirrors OcrConfig() being constructed fresh
    per parser instance), so tests can monkeypatch env vars and see the
    change take effect immediately.
    """
    return OcrSamplingConfig(
        enabled=get_bool_from_env("PAPERLESS_OCR_SAMPLE_CHECK_ENABLED", "NO"),
        missing_threshold=get_float_from_env(
            "PAPERLESS_OCR_SAMPLE_MISSING_THRESHOLD",
            0.10,
        ),
        crop_fraction=get_float_from_env(
            "PAPERLESS_OCR_SAMPLE_CROP_FRACTION",
            0.25,
        ),
        dpi=get_int_from_env("PAPERLESS_OCR_SAMPLE_DPI", 200),
        min_words=get_int_from_env("PAPERLESS_OCR_SAMPLE_MIN_WORDS", 5),
    )
