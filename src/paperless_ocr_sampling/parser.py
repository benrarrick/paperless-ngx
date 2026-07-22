from __future__ import annotations

from pathlib import Path

from paperless.models import ModeChoices
from paperless.parsers.tesseract import RasterisedDocumentParser
from paperless_ocr_sampling.config import get_ocr_sampling_config


class SampledAutoDocumentParser(RasterisedDocumentParser):
    """
    Overrides only the "does this PDF already have a usable text layer"
    decision: when the inherited heuristic says yes, verifies that against
    a sample OCR pass over page 1 before trusting it. See
    OCR_SAMPLE_VERIFICATION.md for the full design rationale.
    """

    name = "Paperless-ngx Tesseract OCR Parser (Sampled Verification)"

    @classmethod
    def score(
        cls,
        mime_type: str,
        filename: str,
        path: Path | None = None,
    ) -> int | None:
        if mime_type != "application/pdf":
            return None
        if not get_ocr_sampling_config().enabled:
            return None
        return 15  # > builtin Tesseract's 10, < RemoteDocumentParser's 20

    def _has_reliable_text_layer(
        self,
        document_path: Path,
        text_original: str | None,
    ) -> bool:
        if not super()._has_reliable_text_layer(document_path, text_original):
            return False

        if self.settings.mode != ModeChoices.AUTO:
            # Only AUTO's skip_text decision actually depends on this value
            # (FORCE/REDO already ignore it via construct_ocrmypdf_parameters;
            # OFF only logs it) — don't pay for a sampling OCR pass in modes
            # where it can't change anything.
            return True

        from paperless_ocr_sampling.sampling import verify_text_layer_with_sample

        return verify_text_layer_with_sample(document_path, self.log)
