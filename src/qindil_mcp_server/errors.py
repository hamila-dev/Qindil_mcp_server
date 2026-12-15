"""Errors whose message is safe to show to the AI app."""


class QindilError(Exception):
    """Base class. `code` goes to the audit log, the message goes to the caller."""

    code = "error"


class PermissionDenied(QindilError):
    code = "permission_denied"


class LimitReached(QindilError):
    code = "limit_reached"


class InvalidInput(QindilError):
    code = "invalid_input"


class NotFound(QindilError):
    code = "not_found"


class Unavailable(QindilError):
    code = "unavailable"
