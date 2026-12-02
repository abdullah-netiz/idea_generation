"""Storage-level errors raised by repositories (translated to HTTP errors by the services)."""

from sqlalchemy.exc import IntegrityError

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"


class RepositoryError(Exception):
    pass


class DuplicateKeyError(RepositoryError):
    """A row with the same unique key already exists."""


class MissingReferenceError(RepositoryError):
    """A referenced row (foreign key) does not exist."""


def translate_integrity_error(e: IntegrityError, what: str) -> RepositoryError:
    sqlstate = getattr(e.orig, "sqlstate", None)
    if sqlstate == FOREIGN_KEY_VIOLATION:
        return MissingReferenceError(f"{what}: referenced row does not exist")
    if sqlstate == UNIQUE_VIOLATION:
        return DuplicateKeyError(f"{what}: already exists")
    return RepositoryError(f"{what}: integrity error")
