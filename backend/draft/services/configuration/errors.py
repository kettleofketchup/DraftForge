"""Typed hero-draft configuration and submission failures."""

from draft.catalogs.validation import ConfigurationError


class SubmissionError(ValueError):
    def __init__(self, code: str, detail: str, *, forbidden: bool = False) -> None:
        self.code = code
        self.detail = detail
        self.forbidden = forbidden
        super().__init__(detail)


__all__ = ["ConfigurationError", "SubmissionError"]
