"""Permissions a member can give to an AI app."""

from collections.abc import Set

from .errors import PermissionDenied

PROFILE_READ = "profile:read"
CONTACTS_READ = "contacts:read"
EVENTS_READ = "events:read"
CONTACTS_WRITE = "contacts:write"
FOLLOWUPS_WRITE = "followups:write"
CARD_WRITE = "card:write"

DEFAULT_ON = frozenset({PROFILE_READ, CONTACTS_READ, EVENTS_READ})
ALL_SCOPES = DEFAULT_ON | {CONTACTS_WRITE, FOLLOWUPS_WRITE, CARD_WRITE}


def effective(granted: Set[str], token_scopes: Set[str]) -> frozenset[str]:
    """What the AI app may do right now.

    The member's choices in the product decide. If the token also carries Qindil
    scopes they can only narrow those choices, never widen them.
    """
    known = granted & ALL_SCOPES
    in_token = token_scopes & ALL_SCOPES
    return frozenset(known & in_token if in_token else known)


def require(allowed: Set[str], scope: str) -> None:
    if scope not in allowed:
        raise PermissionDenied(
            f"The member has not given this AI app the '{scope}' permission. "
            "They can turn it on in the product, under Connected AI apps."
        )
