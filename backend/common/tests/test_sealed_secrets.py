import base64
import json
from collections.abc import Callable

from django.test import SimpleTestCase

from common.sealed_secrets import (
    SealedSecretError,
    load_key_ring,
    open_sealed,
    seal,
)

OLD = {"id": "old", "key": base64.b64encode(b"o" * 32).decode()}
NEW = {"id": "new", "key": base64.b64encode(b"n" * 32).decode()}
CONTEXT = {"owner": 7, "purpose": "webhook"}


def ring(*entries: dict[str, str]) -> list[tuple[str, bytes]]:
    return load_key_ring(json.dumps(list(entries)))


class SealedSecretTests(SimpleTestCase):
    def assert_code(
        self, code: str, call: Callable[..., object], *args: object, **kw: object
    ) -> None:
        with self.assertRaises(SealedSecretError) as caught:
            call(*args, **kw)
        self.assertEqual(caught.exception.code, code)

    def test_round_trip_and_envelope_shape(self) -> None:
        keys = ring(OLD)
        token = seal("private-value", context=CONTEXT, keys=keys)
        self.assertNotIn("private-value", token)
        self.assertEqual(set(json.loads(token)), {"v", "kid", "nonce", "ciphertext"})
        self.assertEqual(json.loads(token)["v"], 1)
        self.assertEqual(json.loads(token)["kid"], "old")
        self.assertEqual(
            open_sealed(token, context=CONTEXT, keys=keys), "private-value"
        )
        self.assertNotEqual(token, seal("private-value", context=CONTEXT, keys=keys))

    def test_context_is_bound(self) -> None:
        keys = ring(OLD)
        token = seal("private-value", context=CONTEXT, keys=keys)
        for context in (
            {"owner": 8, "purpose": "webhook"},
            {"owner": "7", "purpose": "webhook"},
            {"owner": 7},
            {**CONTEXT, "extra": 1},
        ):
            with self.subTest(context=context):
                self.assert_code(
                    "token_invalid", open_sealed, token, context=context, keys=keys
                )

    def test_rotation_seals_with_first_key_and_opens_with_any(self) -> None:
        old = seal("private-value", context=CONTEXT, keys=ring(OLD))
        rotated = ring(NEW, OLD)
        self.assertEqual(
            open_sealed(old, context=CONTEXT, keys=rotated), "private-value"
        )
        new = seal("private-value", context=CONTEXT, keys=rotated)
        self.assertEqual(json.loads(new)["kid"], "new")
        self.assertEqual(
            open_sealed(new, context=CONTEXT, keys=ring(NEW)), "private-value"
        )
        self.assert_code(
            "key_unavailable", open_sealed, old, context=CONTEXT, keys=ring(NEW)
        )

    def test_tampered_tokens_are_rejected(self) -> None:
        keys = ring(OLD)
        token = seal("private-value", context=CONTEXT, keys=keys)
        raw = json.loads(token)
        for broken in (
            token[:-4] + "AAAA",
            "not-json",
            "{}",
            json.dumps({**raw, "v": 2}),
            json.dumps({**raw, "v": True}),
            json.dumps({**raw, "nonce": base64.b64encode(b"x" * 8).decode()}),
            "x" * (32 * 1024 + 1),
        ):
            with self.subTest(broken=broken[:40]):
                self.assert_code(
                    "token_invalid", open_sealed, broken, context=CONTEXT, keys=keys
                )

    def test_invalid_rings_contexts_and_secrets(self) -> None:
        for value in (
            "",
            "[]",
            json.dumps([OLD, OLD]),
            json.dumps([{"id": "x", "key": "short"}]),
            json.dumps({"key": "wrong"}),
            json.dumps([OLD, {"id": "bad", "key": "!"}]),
            json.dumps([{"id": "bad id", "key": OLD["key"]}]),
        ):
            with self.subTest(value=value):
                self.assert_code("keys_unavailable", load_key_ring, value)
        keys = ring(OLD)
        for context in ({}, {"v": 1}, {"secret": "x"}, {"Owner": 1}, {"owner": True}):
            with self.subTest(context=context):
                self.assert_code(
                    "context_invalid", seal, "value", context=context, keys=keys
                )
        for secret in ("", "\ud800", None):
            with self.subTest(secret=secret):
                self.assert_code(
                    "secret_invalid", seal, secret, context=CONTEXT, keys=keys
                )
        self.assert_code("keys_unavailable", seal, "value", context=CONTEXT, keys=[])
