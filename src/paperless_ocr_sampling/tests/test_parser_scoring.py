import logging
from unittest.mock import patch

from paperless.models import ModeChoices
from paperless_ocr_sampling.parser import SampledAutoDocumentParser


def test_score_none_when_disabled():
    with patch.dict("os.environ", {"PAPERLESS_OCR_SAMPLE_CHECK_ENABLED": "NO"}):
        assert SampledAutoDocumentParser.score("application/pdf", "doc.pdf") is None


def test_score_none_for_non_pdf_mimetype():
    with patch.dict("os.environ", {"PAPERLESS_OCR_SAMPLE_CHECK_ENABLED": "YES"}):
        assert SampledAutoDocumentParser.score("image/png", "doc.png") is None


def test_score_15_when_enabled_for_pdf():
    with patch.dict("os.environ", {"PAPERLESS_OCR_SAMPLE_CHECK_ENABLED": "YES"}):
        assert SampledAutoDocumentParser.score("application/pdf", "doc.pdf") == 15


def test_has_reliable_text_layer_short_circuits_when_base_says_no_text(tmp_path):
    parser = SampledAutoDocumentParser.__new__(SampledAutoDocumentParser)
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    with patch(
        "paperless.parsers.tesseract.RasterisedDocumentParser._has_reliable_text_layer",
        return_value=False,
    ):
        assert parser._has_reliable_text_layer(document_path, None) is False


def test_has_reliable_text_layer_skips_sampling_outside_auto_mode(tmp_path):
    parser = SampledAutoDocumentParser.__new__(SampledAutoDocumentParser)
    parser.settings = type("Settings", (), {"mode": ModeChoices.FORCE})()
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    with (
        patch(
            "paperless.parsers.tesseract.RasterisedDocumentParser._has_reliable_text_layer",
            return_value=True,
        ),
        patch(
            "paperless_ocr_sampling.sampling.verify_text_layer_with_sample",
        ) as mock_verify,
    ):
        assert parser._has_reliable_text_layer(document_path, "some text") is True
        mock_verify.assert_not_called()


def test_has_reliable_text_layer_defers_to_sampling_in_auto_mode(tmp_path):
    parser = SampledAutoDocumentParser.__new__(SampledAutoDocumentParser)
    parser.settings = type("Settings", (), {"mode": ModeChoices.AUTO})()
    parser.log = logging.getLogger(__name__)
    document_path = tmp_path / "doc.pdf"
    document_path.touch()

    with (
        patch(
            "paperless.parsers.tesseract.RasterisedDocumentParser._has_reliable_text_layer",
            return_value=True,
        ),
        patch(
            "paperless_ocr_sampling.sampling.verify_text_layer_with_sample",
            return_value=False,
        ) as mock_verify,
    ):
        assert parser._has_reliable_text_layer(document_path, "some text") is False
        mock_verify.assert_called_once()
