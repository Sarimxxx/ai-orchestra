"""Template error hierarchy (README.md, "Error rules")."""


class TemplateError(Exception):
    """Base class for all template rendering errors."""


class MissingVariableError(TemplateError):
    """Raised when a variable path cannot be resolved and no default applies."""


class UnknownFilterError(TemplateError):
    """Raised when an expression names an unregistered filter."""


class FilterError(TemplateError):
    """Raised when a filter receives bad arguments or fails to convert its input."""
