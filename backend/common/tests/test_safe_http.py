import gzip
import http.client
import json
import logging
import os
import re
import socket
import ssl
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace, TracebackType
from unittest.mock import MagicMock, patch

import dns.resolver
from django.test import SimpleTestCase
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError
from urllib3.util import connection as urllib3_connection

from common.safe_http import client, tls
from common.safe_http.client import (
    SafeHttpError,
    _render,
    canonical_url,
    public_origin,
    request_bytes,
    request_json,
)
from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.types import SafeHttpRequest
from common.tests.fixtures.safe_http.certs import make_tls_pair
from common.tests.fixtures.safe_http.tls_server import tls_endpoint

PUBLIC = "93.184.216.34"
URL = "https://sync.example/ratings"


class ConnectedSocket:
    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock

    def __getattr__(self, name: str) -> object:
        return getattr(self.sock, name)


class TlsFixture:
    def __init__(
        self,
        cert: Path,
        key: Path,
        response: bytes = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}",
        *,
        stall: bool = False,
        observe_eof: bool = False,
        stall_handshake: bool = False,
    ) -> None:
        self.client, self.server = socket.socketpair()
        self.response = response
        self.stall = stall
        self.observe_eof = observe_eof
        self.stall_handshake = stall_handshake
        self.eof = threading.Event()
        self.dials: list[object] = []
        self.names: list[str | None] = []
        self.request = b""
        self.errors: list[Exception] = []
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        self.context.set_servername_callback(self.on_name)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.release = threading.Event()

    def on_name(
        self, sock: ssl.SSLSocket, name: str | None, ctx: ssl.SSLContext
    ) -> None:
        self.names.append(name)

    def serve(self) -> None:
        if self.stall_handshake:
            self.release.wait(3)
            return
        try:
            with self.context.wrap_socket(self.server, server_side=True) as sock:
                sock.settimeout(3)
                while b"\r\n\r\n" not in self.request:
                    chunk = sock.recv(4096)
                    if not chunk:
                        return
                    self.request += chunk
                head, _, body = self.request.partition(b"\r\n\r\n")
                length = re.search(rb"(?im)^content-length:\s*(\d+)\s*$", head)
                while length and len(body) < int(length.group(1)):
                    chunk = sock.recv(4096)
                    if not chunk:
                        return
                    body += chunk
                    self.request += chunk
                sock.sendall(self.response)
                if self.observe_eof and not sock.recv(1):
                    self.eof.set()
                if self.stall:
                    self.release.wait(3)
        except (OSError, ssl.SSLError) as exc:
            self.errors.append(exc)

    def __enter__(self) -> "TlsFixture":
        self.thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release.set()
        self.client.close()
        self.server.close()
        self.thread.join(4)

    def dial(
        self, address: object, timeout: float | None = None, **_: object
    ) -> ConnectedSocket:
        self.dials.append(address)
        self.client.settimeout(timeout)
        return ConnectedSocket(self.client)


class SafeHttpTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        path = Path(directory.name)
        cls.cert, cls.key = make_tls_pair(path)
        cls.untrusted_cert, _ = make_tls_pair(path)

    def fixture(self, *args: object, **kwargs: object) -> TlsFixture:
        return TlsFixture(self.cert, self.key, *args, **kwargs)

    @contextmanager
    def connected(self, server: TlsFixture, ca: Path | None = None) -> Iterator[None]:
        with (
            patch.object(tls, "_resolve", return_value=(PUBLIC,)),
            patch.object(urllib3_connection, "create_connection", server.dial),
            patch.object(tls, "CA_CERTS", str(ca or self.cert)),
        ):
            yield

    def assert_code(
        self, request: SafeHttpRequest, code: str, **kwargs: object
    ) -> None:
        with self.assertRaises(SafeHttpError) as caught:
            request_json(request, deadline=time.monotonic() + 2, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_public_origin_rejects_missing_host(self) -> None:
        with (
            patch.object(client, "canonical_url", return_value="https:///a"),
            self.assertRaises(SafeHttpError) as caught,
        ):
            public_origin("https://adaptor.example/a")
        self.assertEqual(caught.exception.code, "invalid_url")

    def test_public_origin_checks_every_answer_without_sending(self) -> None:
        with (
            patch.object(tls, "_resolve", return_value=(PUBLIC,)),
            patch.object(
                urllib3_connection, "create_connection", side_effect=AssertionError
            ),
        ):
            self.assertEqual(
                public_origin("https://Sync.example/a"), "https://sync.example:443"
            )
        with (
            patch.object(tls, "_resolve", return_value=(PUBLIC, "10.0.0.1")),
            self.assertRaises(SafeHttpError) as caught,
        ):
            public_origin(URL)
        self.assertEqual(caught.exception.code, "unsafe_address")

    def test_request_bytes_returns_raw_body_and_canonical_encoding(self) -> None:
        response = (
            b"HTTP/1.1 429 Too Many Requests\r\nRetry-After: "
            + b"9" * 80
            + b"\r\nContent-Length: 5\r\n\r\nnot{}"
        )
        request = SafeHttpRequest(
            url=URL,
            method="POST",
            body={"b": "\u00e9", "a": 1},
            body_encoding="canonical",
        )
        with self.fixture(response) as server, self.connected(server):
            raw = request_bytes(request, deadline=time.monotonic() + 2)
        self.assertEqual((raw.status, raw.body), (429, b"not{}"))
        self.assertEqual(raw.retry_after, "9" * 64)
        self.assertIn(b"Content-Type: application/json; charset=utf-8", server.request)
        _, body, _ = client._render(request, canonical_url(URL))
        self.assertEqual(body, '{"a":1,"b":"\u00e9"}'.encode())

    def test_canonical_idna_ip_and_url_policy(self) -> None:
        self.assertEqual(
            canonical_url("https://BÜCHER.example:443/a"),
            "https://xn--bcher-kva.example/a",
        )
        self.assertEqual(
            canonical_url("https://[2606:4700:4700::1111]/"),
            "https://[2606:4700:4700::1111]/",
        )
        for url in (
            "http://example.com/",
            "https://example.com:444/",
            "https://user:pass@example.com/",
            "https://example.com/#fragment",
            "https://example.com/#",
            "https://example.com/?key=x",
            "https://example.com\\@evil.com/",
            "https://example.com./",
            "https://example.com:/",
            "https://example.com/\n",
            "https://[fe80::1%25eth0]/",
            "https://127.1/",
            "https://2130706433/",
            "https://0x7f000001/",
            "https://example.com/%0d%0aX:yes",
        ):
            with self.subTest(url=url), self.assertRaises(SafeHttpError):
                canonical_url(url)

    def test_origin_is_canonical_and_rejects_ambiguous_urls(self) -> None:
        self.assertEqual(
            canonical_origin("https://EXAMPLE.com/path"), "https://example.com:443"
        )
        self.assertEqual(
            canonical_origin("https://bücher.example:8443/a"),
            "https://xn--bcher-kva.example:8443",
        )
        self.assertEqual(
            canonical_origin("https://[2606:4700::1111]/a"),
            "https://[2606:4700::1111]:443",
        )
        for value in (
            "http://example.com",
            "https://user:pass@example.com",
            "https://example.com/#fragment",
            "https://example.com:bad",
            "https://example.com:0",
            "https://[2606:4700::1111%eth0]/",
            "https://example.com\\@evil.example",
            "https://example.com\n",
        ):
            with self.subTest(value=value), self.assertRaises(InvalidOriginError) as c:
                canonical_origin(value)
            self.assertEqual(c.exception.code, "invalid_origin")

    def test_any_unsafe_answer_rejects_all(self) -> None:
        for address in (
            "0.0.0.0",
            "10.0.0.1",
            "127.0.0.1",
            "169.254.169.254",
            "172.16.0.1",
            "192.168.1.1",
            "100.100.100.200",
            "192.0.2.1",
            "224.0.0.1",
            "240.0.0.1",
            "::",
            "::1",
            "fc00::1",
            "fe80::1",
            "ff02::1",
            "2001:db8::1",
            "::ffff:93.184.216.34",
            "::93.184.216.34",
            "2002:5db8:d822::1",
            "2001:0:4136:e378:8000:63bf:3fff:fdd2",
            "64:ff9b::a9fe:a9fe",
            "64:ff9b:1::1",
        ):
            with (
                self.subTest(address=address),
                patch.object(tls, "_resolve", return_value=(PUBLIC, address)),
                patch.object(
                    urllib3_connection,
                    "create_connection",
                    side_effect=AssertionError("unsafe dial"),
                ),
            ):
                self.assert_code(SafeHttpRequest(url=URL), "unsafe_address")

    def call_fixture(
        self,
        server: TlsFixture,
        request: SafeHttpRequest | None = None,
        **kwargs: object,
    ) -> object:
        with self.connected(server):
            return request_json(
                request or SafeHttpRequest(url=URL),
                deadline=time.monotonic() + 2,
                **kwargs,
            )

    def test_idempotency_header_and_non_json_bodies(self) -> None:
        key = "0f8c2b6e-1d2a-4c3b-9e5f-7a6b5c4d3e2f"
        with self.fixture() as server:
            self.call_fixture(server, SafeHttpRequest(url=URL, idempotency_key=key))
        self.assertIn(f"Idempotency-Key: {key}".encode(), server.request)
        with self.assertRaises(ValueError):
            SafeHttpRequest(url=URL, idempotency_key="bad\r\nX-Injected: 1")
        with self.fixture(
            b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nnope"
        ) as server:
            with self.assertRaises(SafeHttpError) as caught:
                self.call_fixture(server)
        self.assertEqual(caught.exception.code, "invalid_json")
        with self.fixture(
            b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 4\r\n\r\nnope"
        ) as server:
            response = self.call_fixture(server)
        self.assertEqual(response.status, 502)
        self.assertIsNone(response.data)

    def test_rebinding_never_redials_hostname(self) -> None:
        with (
            self.fixture() as server,
            patch.object(
                socket, "getaddrinfo", side_effect=AssertionError("hostname redial")
            ),
        ):
            result = self.call_fixture(server)
            self.assertEqual(result.data, {})
            self.assertEqual(server.dials, [(PUBLIC, 443)])

    def test_real_tcp_socket_retains_numeric_dial_and_original_tls_name(self) -> None:
        with tls_endpoint(self.cert, self.key) as server:
            with (
                patch.object(tls, "_resolve", return_value=(PUBLIC,)),
                patch.object(urllib3_connection, "create_connection", server.dial),
                patch.object(tls, "CA_CERTS", str(self.cert)),
            ):
                response = request_json(
                    SafeHttpRequest(url=URL), deadline=time.monotonic() + 2
                )
            self.assertEqual(response.data, {"ok": True})
            self.assertEqual(server.targets, [(PUBLIC, 443)])
            self.assertEqual(server.sni, ["sync.example"])
            self.assertIn(b"Host: sync.example\r\n", server.received)

    def test_untrusted_certificate_is_refused(self) -> None:
        for ca in (self.untrusted_cert, None):
            with self.subTest(ca=ca), self.fixture() as server:
                with (
                    patch.object(tls, "_resolve", return_value=(PUBLIC,)),
                    patch.object(urllib3_connection, "create_connection", server.dial),
                    patch.object(tls, "CA_CERTS", str(ca) if ca else None),
                ):
                    self.assert_code(SafeHttpRequest(url=URL), "tls_failed")
                self.assertEqual(server.request, b"")

    def test_tls_sni_host_and_certificate_use_original_hostname(self) -> None:
        with self.fixture() as server:
            self.call_fixture(server)
            self.assertEqual(server.names, ["sync.example"])
            self.assertIn(b"Host: sync.example\r\n", server.request)
        with self.fixture() as server:
            with self.assertRaises(SafeHttpError) as caught:
                self.call_fixture(server, SafeHttpRequest(url="https://wrong.example/"))
            self.assertEqual(caught.exception.code, "tls_failed")
            self.assertEqual(server.request, b"")

    def test_redirect_proxy_cookie_netrc_forbidden(self) -> None:
        response = b"HTTP/1.1 302 Found\r\nLocation: https://127.0.0.1/\r\nSet-Cookie: session=secret\r\nContent-Length: 0\r\n\r\n"
        with (
            self.fixture(response) as server,
            patch.dict(
                os.environ,
                {"HTTPS_PROXY": "http://127.0.0.1:1", "NETRC": "/nonexistent"},
            ),
        ):
            with self.assertRaises(SafeHttpError) as caught:
                self.call_fixture(server)
            self.assertEqual(caught.exception.code, "redirect_forbidden")
            self.assertEqual(len(server.dials), 1)
            self.assertNotIn(b"Cookie:", server.request)
            self.assertNotIn(b"Authorization:", server.request)

    def test_close_delimited_redirect_releases_socket_with_retained_exception(
        self,
    ) -> None:
        for response, code in (
            (
                b"HTTP/1.1 302 Found\r\nConnection: close\r\nLocation: /elsewhere\r\n\r\n",
                "redirect_forbidden",
            ),
            (
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 2, 3\r\n\r\n{}",
                "network_failed",
            ),
        ):
            retained: list[SafeHttpError] = []
            with (
                self.subTest(code=code),
                self.fixture(response, observe_eof=True) as server,
            ):
                try:
                    self.call_fixture(server)
                except SafeHttpError as exc:
                    retained.append(exc)
                self.assertEqual(retained[0].code, code)
                self.assertIsNotNone(retained[0].__traceback__)
                self.assertTrue(
                    server.eof.wait(0.5), "response socket retained by traceback"
                )

    def test_parser_seam_handles_chunking_and_truncation(self) -> None:
        cases = (
            (b"Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n", True),
            (b"Transfer-Encoding: chunked\r\n\r\nZ\r\n{}\r\n", False),
            (b"Content-Length: 3\r\n\r\n{}", False),
            (b"Content-Length: 2, 3\r\n\r\n{}", False),
        )
        for body, success in cases:
            with (
                self.subTest(body=body),
                self.fixture(b"HTTP/1.1 200 OK\r\n" + body) as server,
            ):
                if success:
                    self.assertEqual(self.call_fixture(server).data, {})
                else:
                    with self.assertRaises(SafeHttpError):
                        self.call_fixture(server)

    def test_close_delimited_and_partial_headers_share_deadline(self) -> None:
        for response in (
            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n{",
            b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 20\r\n\r\n{",
            b"HTTP/1.1 200 OK\r\nX-Incomplete:",
        ):
            start = time.monotonic()
            with (
                self.subTest(response=response),
                self.fixture(response, stall=True) as server,
            ):
                with self.connected(server):
                    with self.assertRaises(SafeHttpError) as caught:
                        request_json(SafeHttpRequest(url=URL), deadline=start + 0.2)
                self.assertEqual(caught.exception.code, "deadline_exceeded")
            self.assertLess(time.monotonic() - start, 1)

    def test_slow_tls_handshake_uses_absolute_deadline(self) -> None:
        start = time.monotonic()
        with self.fixture(stall_handshake=True) as server:
            with self.connected(server):
                with self.assertRaises(SafeHttpError) as caught:
                    request_json(SafeHttpRequest(url=URL), deadline=start + 0.2)
            self.assertEqual(caught.exception.code, "deadline_exceeded")
        self.assertLess(time.monotonic() - start, 1)

    def test_decompression_bomb_stops_at_cap(self) -> None:
        compressed = gzip.compress(b'"' + b"a" * 2000000 + b'"')
        response = (
            b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: "
            + str(len(compressed)).encode()
            + b"\r\n\r\n"
            + compressed
        )
        with self.fixture(response) as server:
            with self.assertRaises(SafeHttpError) as caught:
                self.call_fixture(server, max_bytes=1024)
            self.assertEqual(caught.exception.code, "response_too_large")

    def test_dns_resolves_both_families_within_the_deadline(self) -> None:
        lifetimes: list[float] = []

        def resolve(host: str, rdtype: str, **kwargs: object) -> list[object]:
            lifetimes.append(kwargs["lifetime"])
            self.assertIs(kwargs["search"], False)
            address = PUBLIC if rdtype == "A" else "2606:4700::1111"
            return [SimpleNamespace(address=address)]

        resolver = MagicMock()
        resolver.resolve.side_effect = resolve
        deadline = time.monotonic() + 0.5
        with patch.object(tls.dns.resolver, "Resolver", return_value=resolver):
            answers = tls._resolve("sync.example", deadline)
        self.assertEqual(answers, (PUBLIC, "2606:4700::1111"))
        self.assertEqual(len(lifetimes), 2)
        self.assertTrue(all(0 < lifetime <= 0.5 for lifetime in lifetimes))
        for error, code in (
            (
                dns.resolver.LifetimeTimeout(timeout=0.01, errors=[]),
                "deadline_exceeded",
            ),
            (dns.resolver.NXDOMAIN(), "dns_failed"),
            (dns.resolver.NoNameservers(), "dns_failed"),
        ):
            resolver.resolve.side_effect = error
            with (
                self.subTest(code=code),
                patch.object(tls.dns.resolver, "Resolver", return_value=resolver),
                self.assertRaises(SafeHttpError) as caught,
            ):
                tls._resolve("sync.example", time.monotonic() + 0.5)
            self.assertEqual(caught.exception.code, code)
        resolver.resolve.side_effect = lambda *args, **kwargs: []
        with (
            patch.object(tls.dns.resolver, "Resolver", return_value=resolver),
            self.assertRaises(SafeHttpError) as caught,
        ):
            tls._resolve("sync.example", time.monotonic() + 0.5)
        self.assertEqual(caught.exception.code, "dns_failed")

    def test_slow_stream_shares_absolute_deadline(self) -> None:
        start = time.monotonic()
        with self.fixture(
            b"HTTP/1.1 200 OK\r\nContent-Length: 20\r\n\r\n{", stall=True
        ) as server:
            with self.connected(server):
                with self.assertRaises(SafeHttpError) as caught:
                    request_json(SafeHttpRequest(url=URL), deadline=start + 0.2)
            self.assertEqual(caught.exception.code, "deadline_exceeded")
        self.assertLess(time.monotonic() - start, 1)

    def test_credentials_cannot_cross_origins(self) -> None:
        for origin in (None, "https://other.example:443"):
            request = SafeHttpRequest(
                url=URL,
                auth="bearer",
                credential="super-secret",
                credential_origin=origin,
            )
            with patch.object(
                tls, "_resolve", side_effect=AssertionError("must not dial")
            ):
                self.assert_code(request, "invalid_credential")

    def test_exception_with_secret_url_never_stringified(self) -> None:
        class SecretError(Exception):
            def __str__(self) -> str:
                raise AssertionError("secret exception stringified")

        with patch.object(tls, "_resolve", side_effect=SecretError("secret-url")):
            self.assert_code(SafeHttpRequest(url=URL), "network_failed")

    def test_urllib3_logs_never_include_rendered_query(self) -> None:
        response = b"HTTP/1.1 200 OK\r\nmalformed header\r\nContent-Length: 2\r\n\r\n{}"
        request = SafeHttpRequest(
            url=URL,
            auth="api_key_field",
            credential="super-secret",
            credential_origin="https://sync.example:443",
            credential_field={"location": "query", "key": "key"},
        )
        captured = StringIO()
        handler = logging.StreamHandler(captured)
        loggers = [
            logging.getLogger(name)
            for name in ("urllib3.connection", "urllib3.connectionpool")
        ]
        levels = [logger.level for logger in loggers]
        for logger in loggers:
            logger.addHandler(handler)
            logger.setLevel(logging.DEBUG)
        try:
            with self.fixture(response) as server:
                self.call_fixture(server, request)
        finally:
            for logger, level in zip(loggers, levels, strict=True):
                logger.removeHandler(handler)
                logger.setLevel(level)
        self.assertNotIn("super-secret", captured.getvalue())

    def test_process_debug_http_setting_never_prints_credentials(self) -> None:
        request = SafeHttpRequest(
            url=URL,
            auth="bearer",
            credential="super-secret",
            credential_origin="https://sync.example:443",
        )
        output = StringIO()
        with (
            self.fixture() as server,
            patch.object(http.client.HTTPConnection, "debuglevel", 1),
            redirect_stdout(output),
        ):
            self.call_fixture(server, request)
        self.assertNotIn("super-secret", output.getvalue())

    def test_query_auth_does_not_enter_exported_telemetry_or_repr(self) -> None:
        provider = TracerProvider()
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        request = SafeHttpRequest(
            url=URL,
            auth="api_key_field",
            credential="super-secret",
            credential_origin="https://sync.example:443",
            credential_field={"location": "query", "key": "key"},
            query={"page": 1},
        )
        self.assertNotIn("super-secret", repr(request))
        with (
            self.fixture() as server,
            patch.object(client, "tracer", provider.get_tracer("test")),
        ):
            self.call_fixture(server, request)
            self.assertIn(b"?page=1&key=super-secret ", server.request)
        spans = exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0].name, "common.safe_http")
        serialized = json.dumps([span.to_json() for span in spans])
        self.assertNotIn("super-secret", serialized)
        self.assertNotIn("?page", serialized)
        provider.shutdown()


class RequestBudgetTests(SimpleTestCase):
    def test_survey_opt_in_does_not_expand_default_budget(self) -> None:
        for limit in (0, -1, 8388609, True, "8388608"):
            with self.subTest(limit=limit), self.assertRaises(ValidationError):
                SafeHttpRequest(
                    url="https://receiver.example", request_body_limit=limit
                )
        body = {"answer": "x" * 33000}
        default = SafeHttpRequest(
            url="https://receiver.example/", method="POST", body=body
        )
        with self.assertRaises(SafeHttpError):
            _render(default, default.url)
        large = SafeHttpRequest(
            url=default.url, method="POST", body=body, request_body_limit=8388608
        )
        self.assertGreater(len(_render(large, large.url)[1]), 33000)
        oversized = large.model_copy(update={"body": {"answer": "x" * 8388608}})
        with self.assertRaises(SafeHttpError):
            _render(oversized, oversized.url)
