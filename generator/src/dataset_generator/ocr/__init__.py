"""OCR extraction and Ground Truth evaluation for synthetic tax documents."""

from .evaluator import evaluate_fields


def extract_document(*args, **kwargs):
    """Load the optional OCR extractor only when it is actually requested."""
    from .extractor import extract_document as _extract_document

    return _extract_document(*args, **kwargs)


__all__ = ["evaluate_fields", "extract_document"]
