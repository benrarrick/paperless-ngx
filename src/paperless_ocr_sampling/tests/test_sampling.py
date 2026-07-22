import logging
from unittest.mock import patch

from paperless_ocr_sampling.sampling import _missing_fraction
from paperless_ocr_sampling.sampling import verify_text_layer_with_sample

_LOG = logging.getLogger(__name__)


def test_missing_fraction_none_when_sample_too_small():
    assert _missing_fraction("a b", "a b c d e f g h", min_words=5) is None


def test_missing_fraction_zero_when_fully_covered():
    ocr_text = "the quick brown fox jumps"
    existing_text = "The Quick, Brown Fox! Jumps over the lazy dog."
    assert _missing_fraction(ocr_text, existing_text, min_words=3) == 0.0


def test_missing_fraction_high_when_mostly_absent():
    ocr_text = "residential lease agreement between tenant and landlord regarding property"
    existing_text = "Danielle Grimes 908-723-4828"
    fraction = _missing_fraction(ocr_text, existing_text, min_words=3)
    assert fraction is not None
    assert fraction > 0.5


def test_verify_text_layer_trusts_when_sample_too_small(tmp_path):
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    with (
        patch(
            "paperless_ocr_sampling.sampling._ocr_sample_region",
            return_value="a b",
        ),
        patch(
            "paperless_ocr_sampling.sampling._extract_pdftotext_page1",
            return_value="a b c d e f",
        ),
        patch.dict("os.environ", {"PAPERLESS_OCR_SAMPLE_MIN_WORDS": "5"}),
    ):
        assert verify_text_layer_with_sample(document_path, _LOG)


def test_verify_text_layer_distrusts_on_high_missing_fraction(tmp_path):
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    ocr_text = "residential lease agreement between tenant and landlord regarding property terms"
    existing_text = "Danielle Grimes 908-723-4828"

    with (
        patch(
            "paperless_ocr_sampling.sampling._ocr_sample_region",
            return_value=ocr_text,
        ),
        patch(
            "paperless_ocr_sampling.sampling._extract_pdftotext_page1",
            return_value=existing_text,
        ),
        patch.dict(
            "os.environ",
            {
                "PAPERLESS_OCR_SAMPLE_MISSING_THRESHOLD": "0.10",
                "PAPERLESS_OCR_SAMPLE_MIN_WORDS": "5",
            },
        ),
    ):
        assert not verify_text_layer_with_sample(document_path, _LOG)


def test_verify_text_layer_trusts_on_low_missing_fraction(tmp_path):
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    ocr_text = "residential lease agreement between tenant and landlord"
    existing_text = "RESIDENTIAL LEASE AGREEMENT between Tenant and Landlord, full body text follows"

    with (
        patch(
            "paperless_ocr_sampling.sampling._ocr_sample_region",
            return_value=ocr_text,
        ),
        patch(
            "paperless_ocr_sampling.sampling._extract_pdftotext_page1",
            return_value=existing_text,
        ),
        patch.dict(
            "os.environ",
            {
                "PAPERLESS_OCR_SAMPLE_MISSING_THRESHOLD": "0.10",
                "PAPERLESS_OCR_SAMPLE_MIN_WORDS": "5",
            },
        ),
    ):
        assert verify_text_layer_with_sample(document_path, _LOG)


def test_verify_text_layer_fails_open_on_exception(tmp_path):
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    with patch(
        "paperless_ocr_sampling.sampling._ocr_sample_region",
        side_effect=RuntimeError("tesseract not found"),
    ):
        assert verify_text_layer_with_sample(document_path, _LOG)
