from django.apps import AppConfig


class PaperlessOcrSamplingConfig(AppConfig):
    name = "paperless_ocr_sampling"
    verbose_name = "Paperless OCR Sampling"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from paperless.parsers.registry import register_builtin_parser
        from paperless_ocr_sampling.parser import SampledAutoDocumentParser

        register_builtin_parser(SampledAutoDocumentParser)
