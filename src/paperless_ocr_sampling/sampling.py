from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path

from documents.utils import run_subprocess
from paperless.parsers.utils import read_file_handle_unicode_errors
from paperless_ocr_sampling.config import get_ocr_sampling_config

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def _normalize_to_words(text: str) -> set[str]:
    return {match.group(0).lower() for match in _WORD_RE.finditer(text)}


def _ocr_sample_region(
    document_path: Path,
    dpi: int,
    crop_fraction: float,
    log: logging.Logger,
) -> str:
    """Rasterize page 1, crop to its top `crop_fraction`, and OCR the crop."""
    from pdf2image import convert_from_path

    images = convert_from_path(
        str(document_path),
        dpi=dpi,
        first_page=1,
        last_page=1,
    )
    if not images:
        return ""

    page_image = images[0]
    width, height = page_image.size
    crop_height = max(1, int(height * crop_fraction))
    cropped = page_image.crop((0, 0, width, crop_height))

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        image_path = tmp_path / "sample.png"
        cropped.save(image_path)

        text_stem = tmp_path / "sample"
        run_subprocess(
            ["tesseract", str(image_path), str(text_stem)],
            logger=log,
        )
        text_path = text_stem.with_suffix(".txt")
        if not text_path.is_file():
            return ""
        return read_file_handle_unicode_errors(text_path, log=log) or ""


def _extract_pdftotext_page1(
    document_path: Path,
    log: logging.Logger,
) -> str | None:
    """Same shape as extract_pdf_text, but limited to page 1 via -f/-l."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = Path(tmpdir) / "page1.txt"
        try:
            run_subprocess(
                [
                    "pdftotext",
                    "-q",
                    "-layout",
                    "-enc",
                    "UTF-8",
                    "-f",
                    "1",
                    "-l",
                    "1",
                    str(document_path),
                    str(out_path),
                ],
                logger=log,
            )
        except Exception:
            log.warning(
                "paperless_ocr_sampling: error extracting page-1 text with pdftotext",
                exc_info=True,
            )
            return None
        return read_file_handle_unicode_errors(out_path, log=log)


def _missing_fraction(
    ocr_sample_text: str,
    existing_text: str,
    min_words: int,
) -> float | None:
    """
    Fraction of words found in the OCR sample that are absent from the
    existing extracted text. Returns None if the sample is too small to
    judge (caller should fail open in that case).

    Deliberately NOT a fuzzy-similarity ratio (e.g. rapidfuzz partial_ratio /
    token_set_ratio) — those are designed to score highly when one string is
    a subset of the other, which is exactly the case we need to catch here
    (sparse form-field text is a genuine subset of the real page content).
    A plain word-set recall check answers the actual question: how much of
    what's really on the page is missing from the existing extraction.
    """
    ocr_words = _normalize_to_words(ocr_sample_text)
    if len(ocr_words) < min_words:
        return None

    existing_words = _normalize_to_words(existing_text)
    missing = ocr_words - existing_words
    return len(missing) / len(ocr_words)


def verify_text_layer_with_sample(document_path: Path, log: logging.Logger) -> bool:
    """
    Sample-verify whether `document_path`'s existing text layer plausibly
    covers what's actually on page 1. Fails open (returns True, i.e. "trust
    the existing text layer") whenever there isn't enough signal to safely
    say otherwise — this is a best-effort safety net, not something that
    should ever block or break consumption.
    """
    config = get_ocr_sampling_config()

    try:
        sample_text = _ocr_sample_region(
            document_path,
            config.dpi,
            config.crop_fraction,
            log,
        )
    except Exception:
        log.warning(
            "paperless_ocr_sampling: sampling OCR failed, trusting existing text layer",
            exc_info=True,
        )
        return True

    existing_text = _extract_pdftotext_page1(document_path, log) or ""

    fraction = _missing_fraction(sample_text, existing_text, config.min_words)
    if fraction is None:
        log.debug(
            "paperless_ocr_sampling: OCR sample too small to judge (<%d words); "
            "trusting existing text layer",
            config.min_words,
        )
        return True

    trusted = fraction <= config.missing_threshold
    log.debug(
        "paperless_ocr_sampling: sample missing_fraction=%.3f threshold=%.3f trusted=%s",
        fraction,
        config.missing_threshold,
        trusted,
    )
    return trusted
