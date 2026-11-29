"""AES-256-GCM sealed secrets bound to a context (authenticated and encrypted).

The first ring key seals; any ring key opens.
"""

import base64
import binascii
import json
import re
import secrets
from collections.abc import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KeyRing = list[tuple[str, bytes]]
Context = Mapping[str, str | int]

VERSION = 1
MAX_TOKEN_CHARS = 32 * 1024
_RESERVED = frozenset({"v", "kid", "secret"})


class SealedSecretError(ValueError):
    """Codes: keys_unavailable, key_unavailable, context_invalid, secret_invalid, token_invalid."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def load_key_ring(value: str) -> KeyRing:
    """Parse a JSON list of {"id", "key"} entries with base64 32-byte keys."""
    try:
        raw = json.loads(value)
        if not isinstance(raw, list) or not raw:
            raise ValueError
        keys: KeyRing = []
        seen: set[str] = set()
        for entry in raw:
            if not isinstance(entry, dict) or set(entry) != {"id", "key"}:
                raise ValueError
            key_id, encoded = entry["id"], entry["key"]
            if (
                not isinstance(key_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key_id)
                or key_id in seen
                or not isinstance(encoded, str)
            ):
                raise ValueError
            key = base64.b64decode(encoded, validate=True)
            if len(key) != 32:
                raise ValueError
            seen.add(key_id)
            keys.append((key_id, key))
        return keys
    except (AttributeError, TypeError, ValueError, binascii.Error):
        raise SealedSecretError("keys_unavailable") from None


def _context(context: Context) -> dict[str, str | int]:
    if not isinstance(context, Mapping) or not context:
        raise SealedSecretError("context_invalid")
    checked: dict[str, str | int] = {}
    for key, value in context.items():
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key)
            or key in _RESERVED
            or type(value) not in (str, int)
        ):
            raise SealedSecretError("context_invalid")
        checked[key] = value
    return checked


def _json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def seal(secret: str, *, context: Context, keys: KeyRing) -> str:
    if not isinstance(secret, str) or not secret:
        raise SealedSecretError("secret_invalid")
    if not keys:
        raise SealedSecretError("keys_unavailable")
    bound = _context(context)
    key_id, key = keys[0]
    nonce = secrets.token_bytes(12)
    try:
        aad = _json({"v": VERSION, "kid": key_id, **bound})
        plaintext = _json({**bound, "secret": secret})
    except UnicodeError:
        raise SealedSecretError("secret_invalid") from None
    encrypted = AESGCM(key).encrypt(nonce, plaintext, aad)
    return _json(
        {
            "v": VERSION,
            "kid": key_id,
            "nonce": base64.b64encode(nonce).decode(),
            "ciphertext": base64.b64encode(encrypted).decode(),
        }
    ).decode()


def open_sealed(token: str, *, context: Context, keys: KeyRing) -> str:
    ring = dict(keys)
    bound = _context(context)
    try:
        if not isinstance(token, str) or len(token) > MAX_TOKEN_CHARS:
            raise ValueError
        raw = json.loads(token)
        if (
            not isinstance(raw, dict)
            or set(raw) != {"v", "kid", "nonce", "ciphertext"}
            or type(raw["v"]) is not int
            or raw["v"] != VERSION
            or not isinstance(raw["kid"], str)
        ):
            raise ValueError
        if raw["kid"] not in ring:
            raise SealedSecretError("key_unavailable")
        nonce = base64.b64decode(raw["nonce"], validate=True)
        encrypted = base64.b64decode(raw["ciphertext"], validate=True)
        if len(nonce) != 12:
            raise ValueError
        aad = _json({"v": VERSION, "kid": raw["kid"], **bound})
        payload = json.loads(AESGCM(ring[raw["kid"]]).decrypt(nonce, encrypted, aad))
        if (
            not isinstance(payload, dict)
            or set(payload) != {*bound, "secret"}
            or any(payload[k] != v for k, v in bound.items())
            or not isinstance(payload["secret"], str)
            or not payload["secret"]
        ):
            raise ValueError
        return payload["secret"]
    except SealedSecretError:
        raise
    except (ValueError, TypeError, KeyError, InvalidTag, binascii.Error, UnicodeError):
        raise SealedSecretError("token_invalid") from None
