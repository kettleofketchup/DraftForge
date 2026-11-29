from django.conf import settings

from common.safe_http.limits import CREDENTIAL_BYTES
from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.sealed_secrets import (
    KeyRing,
    SealedSecretError,
    load_key_ring,
    open_sealed,
    seal,
)

_CODES = {
    "keys_unavailable": "credential_keys_unavailable",
    "key_unavailable": "credential_key_unavailable",
    "context_invalid": "credential_binding_invalid",
    "secret_invalid": "credential_invalid",
    "token_invalid": "credential_invalid",
}


class CredentialError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _credential_error(exc: SealedSecretError) -> CredentialError:
    return CredentialError(_CODES.get(exc.code, "credential_invalid"))


def credential_key_ring() -> KeyRing:
    try:
        return load_key_ring(settings.ORG_API_CREDENTIAL_KEYS)
    except SealedSecretError as exc:
        raise _credential_error(exc) from None


def _binding(*, org_id: int, connection_id: int, origin: str) -> dict[str, str | int]:
    if (
        type(org_id) is not int
        or type(connection_id) is not int
        or org_id < 1
        or connection_id < 1
    ):
        raise CredentialError("credential_binding_invalid")
    try:
        canonical = canonical_origin(origin)
    except InvalidOriginError as exc:
        raise CredentialError(exc.code) from None
    return {
        "org_id": org_id,
        "connection_id": connection_id,
        "origin": canonical,
        "credential_type": "outbound",
    }


def seal_credential(
    secret: str, *, org_id: int, connection_id: int, origin: str
) -> str:
    try:
        if (
            not isinstance(secret, str)
            or not secret
            or len(secret.encode()) > CREDENTIAL_BYTES
            or any(ord(c) < 32 or ord(c) == 127 for c in secret)
        ):
            raise ValueError
    except (ValueError, UnicodeError):
        raise CredentialError("credential_invalid") from None
    keys = credential_key_ring()
    context = _binding(org_id=org_id, connection_id=connection_id, origin=origin)
    try:
        return seal(secret, context=context, keys=keys)
    except SealedSecretError as exc:
        raise _credential_error(exc) from None


def open_credential(
    envelope: str, *, org_id: int, connection_id: int, origin: str
) -> str:
    keys = credential_key_ring()
    context = _binding(org_id=org_id, connection_id=connection_id, origin=origin)
    try:
        return open_sealed(envelope, context=context, keys=keys)
    except SealedSecretError as exc:
        raise _credential_error(exc) from None
