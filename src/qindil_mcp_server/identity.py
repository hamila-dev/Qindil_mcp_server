"""Who is calling. The answer comes only from the verified access token."""

from dataclasses import dataclass

from fastmcp.server.auth import AccessToken

from .errors import PermissionDenied


@dataclass(frozen=True, slots=True)
class Caller:
    member_id: str
    client_id: str
    token_scopes: frozenset[str] = frozenset()


def caller_from_token(token: AccessToken | None, member_claim: str = "sub") -> Caller:
    """Read the member and the AI app from the token; refuse tokens missing either.

    The AI app is read from the claims directly. The library's `client_id` falls
    back to the subject, which would merge every app into one set of permissions.
    """
    claims = token.claims if token else {}
    member_id = claims.get(member_claim)
    client_id = claims.get("client_id") or claims.get("azp")
    if not token or not isinstance(member_id, str) or not member_id.strip():
        raise PermissionDenied("Sign in again: this token does not identify a member.")
    if not isinstance(client_id, str) or not client_id.strip():
        raise PermissionDenied("Sign in again: this token does not identify the AI app.")
    return Caller(member_id, client_id, frozenset(token.scopes or ()))
