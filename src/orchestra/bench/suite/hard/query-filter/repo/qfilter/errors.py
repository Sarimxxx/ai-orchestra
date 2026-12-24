"""Exceptions for qfilter."""


class FilterError(ValueError):
    """Base error for filter parsing and evaluation."""


class FilterSyntaxError(FilterError):
    """Raised on malformed filter expressions."""
