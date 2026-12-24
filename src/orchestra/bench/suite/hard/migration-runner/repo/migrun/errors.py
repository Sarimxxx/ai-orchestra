"""Exceptions for migrun."""


class MigrationError(ValueError):
    """Base error for migration operations."""


class ChecksumMismatchError(MigrationError):
    """Raised when an applied migration's checksum has changed."""


class MissingMigrationError(MigrationError):
    """Raised when an applied migration is missing from the migration list."""


class OutOfOrderError(MigrationError):
    """Raised when attempting to apply a version older than the latest applied."""


class IrreversibleMigrationError(MigrationError):
    """Raised when a rollback batch contains an irreversible migration."""


class DirtyStateError(MigrationError):
    """Raised when a migration is recorded as dirty and requires repair."""


class MigrationExecutionError(MigrationError):
    """Raised when a migration's up or down callable fails."""
