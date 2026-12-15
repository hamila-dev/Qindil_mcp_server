"""References the AI sees instead of real database ids.

A reference is the real id encrypted with AES-GCM, with the member id as
associated data. It needs no storage, works on every instance and after a
restart, and only decrypts for the member it was made for. The nonce is derived
from the member and the id (as in a synthetic IV), so the same item always has
the same reference for the same member.
"""

import base64
import binascii
import hashlib
import hmac

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import InvalidInput

NONCE_BYTES = 12
MAX_REF_LENGTH = 512


class RefCodec:
    def __init__(self, secret: str, kind: str) -> None:
        root = hashlib.sha256(secret.encode()).digest()
        self._nonce_key = hmac.digest(root, f"nonce:{kind}".encode(), "sha256")
        self._aead = AESGCM(hmac.digest(root, f"enc:{kind}".encode(), "sha256"))
        self.kind = kind

    def encode(self, member_id: str, real_id: str) -> str:
        member, plain = member_id.encode(), real_id.encode()
        # The length prefix keeps (member, id) pairs from colliding.
        message = len(member).to_bytes(4) + member + plain
        nonce = hmac.digest(self._nonce_key, message, "sha256")[:NONCE_BYTES]
        sealed = nonce + self._aead.encrypt(nonce, plain, member)
        return f"{self.kind}_{base64.urlsafe_b64encode(sealed).decode().rstrip('=')}"

    def decode(self, member_id: str, ref: str) -> str:
        try:
            kind, _, body = ref.partition("_")
            if kind != self.kind or len(ref) > MAX_REF_LENGTH:
                raise ValueError
            raw = base64.b64decode(body + "=" * (-len(body) % 4), altchars=b"-_", validate=True)
            nonce, sealed = raw[:NONCE_BYTES], raw[NONCE_BYTES:]
            return self._aead.decrypt(nonce, sealed, member_id.encode()).decode()
        except (ValueError, binascii.Error, InvalidTag):
            raise InvalidInput(
                "Unknown reference. Use a `ref` returned by an earlier result in this account."
            ) from None
