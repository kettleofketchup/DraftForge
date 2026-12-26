from django.http import HttpRequest
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory

from common.internal_api.auth import (
    InternalServiceAuth,
    InternalServiceUser,
    IsInternalService,
    _get_client_ip,
)


class InternalServiceAuthTest(TestCase):
    def test_valid_token_authenticates(self):
        factory = APIRequestFactory()
        request = factory.get("/", HTTP_X_INTERNAL_TOKEN="test-secret")
        with override_settings(INTERNAL_SERVICE_TOKEN="test-secret"):
            result = InternalServiceAuth().authenticate(request)
            self.assertIsNotNone(result)
            self.assertIsInstance(result[0], InternalServiceUser)
            self.assertTrue(result[0].is_authenticated)
            self.assertTrue(result[0].is_active)
            self.assertFalse(result[0].is_staff)
            self.assertEqual(result[0].pk, -1)

    def test_missing_token_returns_none(self):
        factory = APIRequestFactory()
        request = factory.get("/")
        with override_settings(INTERNAL_SERVICE_TOKEN="test-secret"):
            self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_wrong_token_returns_none(self):
        factory = APIRequestFactory()
        request = factory.get("/", HTTP_X_INTERNAL_TOKEN="wrong")
        with override_settings(INTERNAL_SERVICE_TOKEN="correct"):
            self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_empty_env_token_rejects_all(self):
        factory = APIRequestFactory()
        request = factory.get("/", HTTP_X_INTERNAL_TOKEN="anything")
        with override_settings(INTERNAL_SERVICE_TOKEN=""):
            self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_token_with_whitespace_fails(self):
        factory = APIRequestFactory()
        request = factory.get("/", HTTP_X_INTERNAL_TOKEN=" test-secret ")
        with override_settings(INTERNAL_SERVICE_TOKEN="test-secret"):
            self.assertIsNone(InternalServiceAuth().authenticate(request))


class IsInternalServiceTest(TestCase):
    def test_allows_internal_user(self):
        class FakeRequest:
            user = InternalServiceUser()

        self.assertTrue(IsInternalService().has_permission(FakeRequest(), None))

    def test_rejects_regular_user(self):
        class FakeRequest:
            class user:
                is_authenticated = True

        self.assertFalse(IsInternalService().has_permission(FakeRequest(), None))

    def test_rejects_staff_user(self):
        """Staff users should NOT pass IsInternalService — service tokens only."""

        class FakeRequest:
            class user:
                is_authenticated = True
                is_staff = True

        self.assertFalse(IsInternalService().has_permission(FakeRequest(), None))


TOKEN = "test-secret"
PUBLIC_CLIENT = "203.0.113.9"
LOBBY_EGRESS = "198.51.100.7"
NGINX_PEER = "172.18.0.5"
CF_EDGE = "162.158.1.2"
CF_WORKER = "2a06:98c0:3600::103"
DEFAULT_NETWORKS = ["127.0.0.1", "::1", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
TRUSTED_WITH_CLOUDFLARE = [*DEFAULT_NETWORKS, "162.158.0.0/15", "2a06:98c0::/29"]
ALLOWED_WITH_LOBBY = [*DEFAULT_NETWORKS, LOBBY_EGRESS]


def _auth_request(remote_addr: str, forwarded_for: str | None = None) -> HttpRequest:
    extra: dict[str, str] = {"REMOTE_ADDR": remote_addr}
    if forwarded_for is not None:
        extra["HTTP_X_FORWARDED_FOR"] = forwarded_for
    return APIRequestFactory().get("/", HTTP_X_INTERNAL_TOKEN=TOKEN, **extra)


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN, INTERNAL_SERVICE_ALLOWED_IPS=None)
class InternalServiceAuthForwardedForTest(TestCase):
    def test_spoofed_leftmost_entry_through_proxy_is_rejected(self) -> None:
        request = _auth_request(NGINX_PEER, f"127.0.0.1, {PUBLIC_CLIENT}")
        self.assertEqual(_get_client_ip(request), PUBLIC_CLIENT)
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_spoofed_private_entry_through_proxy_is_rejected(self) -> None:
        request = _auth_request(NGINX_PEER, f"10.1.2.3, {PUBLIC_CLIENT}")
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    @override_settings(INTERNAL_SERVICE_ALLOWED_IPS=ALLOWED_WITH_LOBBY)
    def test_allowlisted_external_caller_through_proxy_is_accepted(self) -> None:
        request = _auth_request(NGINX_PEER, LOBBY_EGRESS)
        self.assertEqual(_get_client_ip(request), LOBBY_EGRESS)
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    @override_settings(INTERNAL_SERVICE_ALLOWED_IPS=ALLOWED_WITH_LOBBY)
    def test_allowlisted_caller_with_own_forwarded_header_is_accepted(self) -> None:
        request = _auth_request(NGINX_PEER, f"192.0.2.1, {LOBBY_EGRESS}")
        self.assertEqual(_get_client_ip(request), LOBBY_EGRESS)
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    def test_internal_caller_through_proxy_is_accepted(self) -> None:
        request = _auth_request(NGINX_PEER, "172.18.0.9")
        self.assertEqual(_get_client_ip(request), "172.18.0.9")
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    def test_direct_peer_ignores_forwarded_header(self) -> None:
        request = _auth_request(PUBLIC_CLIENT, "127.0.0.1")
        self.assertEqual(_get_client_ip(request), PUBLIC_CLIENT)
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_direct_internal_peer_without_header_is_accepted(self) -> None:
        request = _auth_request("172.18.0.9")
        self.assertEqual(_get_client_ip(request), "172.18.0.9")
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    def test_trusted_proxy_chain_skips_every_trusted_hop(self) -> None:
        request = _auth_request(
            NGINX_PEER, f"127.0.0.1, {PUBLIC_CLIENT}, 10.0.0.4, 10.42.0.7"
        )
        self.assertEqual(_get_client_ip(request), PUBLIC_CLIENT)
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_all_trusted_chain_returns_rightmost(self) -> None:
        request = _auth_request(NGINX_PEER, "10.0.0.4, 10.42.0.7")
        self.assertEqual(_get_client_ip(request), "10.42.0.7")

    def test_unparseable_entry_stops_the_walk(self) -> None:
        request = _auth_request(NGINX_PEER, "127.0.0.1, garbage, 10.0.0.4")
        self.assertEqual(_get_client_ip(request), "garbage")
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_empty_forwarded_header_uses_peer(self) -> None:
        request = _auth_request(NGINX_PEER, " ")
        self.assertEqual(_get_client_ip(request), NGINX_PEER)

    @override_settings(INTERNAL_SERVICE_TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_custom_trusted_proxies_exclude_unlisted_peer(self) -> None:
        request = _auth_request(NGINX_PEER, f"127.0.0.1, {PUBLIC_CLIENT}")
        self.assertEqual(_get_client_ip(request), NGINX_PEER)

    @override_settings(INTERNAL_SERVICE_TRUSTED_PROXIES=[])
    def test_empty_trusted_proxies_never_reads_header(self) -> None:
        request = _auth_request(NGINX_PEER, PUBLIC_CLIENT)
        self.assertEqual(_get_client_ip(request), NGINX_PEER)

    @override_settings(INTERNAL_SERVICE_TRUSTED_PROXIES=["fd00::/8"])
    def test_ipv6_proxy_and_client(self) -> None:
        request = _auth_request("fd00::1", "::1, 2001:db8::5, fd00::2")
        self.assertEqual(_get_client_ip(request), "2001:db8::5")
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    @override_settings(
        INTERNAL_SERVICE_TRUSTED_PROXIES=["fd00::/8"],
        INTERNAL_SERVICE_ALLOWED_IPS=["2001:db8::/32"],
    )
    def test_ipv6_cidr_allowlisted_client_through_proxy_is_accepted(self) -> None:
        request = _auth_request("fd00::1", "2001:db8::5")
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    def test_ipv4_mapped_peer_is_trusted(self) -> None:
        request = _auth_request(f"::ffff:{NGINX_PEER}", f"127.0.0.1, {PUBLIC_CLIENT}")
        self.assertEqual(_get_client_ip(request), PUBLIC_CLIENT)


@override_settings(
    INTERNAL_SERVICE_TOKEN=TOKEN,
    INTERNAL_SERVICE_ALLOWED_IPS=ALLOWED_WITH_LOBBY,
    INTERNAL_SERVICE_TRUSTED_PROXIES=None,
)
class InternalServiceAuthBehindCdnTest(TestCase):
    """Caller -> Cloudflare edge -> nginx -> backend."""

    def test_nginx_real_ip_chain_accepts_lobby(self) -> None:
        # nginx takes CF-Connecting-IP as $remote_addr and appends it.
        request = _auth_request(NGINX_PEER, f"{LOBBY_EGRESS}, {LOBBY_EGRESS}")
        self.assertEqual(_get_client_ip(request), LOBBY_EGRESS)
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    def test_nginx_real_ip_chain_rejects_spoofed_loopback(self) -> None:
        request = _auth_request(
            NGINX_PEER, f"127.0.0.1, {PUBLIC_CLIENT}, {PUBLIC_CLIENT}"
        )
        self.assertEqual(_get_client_ip(request), PUBLIC_CLIENT)
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    def test_untrusted_cdn_edge_is_the_caller(self) -> None:
        request = _auth_request(NGINX_PEER, f"{LOBBY_EGRESS}, {CF_EDGE}")
        self.assertEqual(_get_client_ip(request), CF_EDGE)
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    @override_settings(INTERNAL_SERVICE_TRUSTED_PROXIES=TRUSTED_WITH_CLOUDFLARE)
    def test_trusted_cdn_edge_accepts_lobby(self) -> None:
        request = _auth_request(NGINX_PEER, f"{LOBBY_EGRESS}, {CF_EDGE}")
        self.assertEqual(_get_client_ip(request), LOBBY_EGRESS)
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    @override_settings(INTERNAL_SERVICE_TRUSTED_PROXIES=TRUSTED_WITH_CLOUDFLARE)
    def test_trusted_cdn_edge_rejects_spoofed_loopback(self) -> None:
        request = _auth_request(NGINX_PEER, f"127.0.0.1, {PUBLIC_CLIENT}, {CF_EDGE}")
        self.assertEqual(_get_client_ip(request), PUBLIC_CLIENT)
        self.assertIsNone(InternalServiceAuth().authenticate(request))

    @override_settings(INTERNAL_SERVICE_TRUSTED_PROXIES=TRUSTED_WITH_CLOUDFLARE)
    def test_trusted_cdn_chain_with_no_client_hop_is_rejected(self) -> None:
        # A Worker subrequest arrives from Cloudflare's own range with a
        # caller-chosen X-Forwarded-For.
        request = _auth_request(NGINX_PEER, f"127.0.0.1, {CF_WORKER}, {CF_EDGE}")
        self.assertEqual(_get_client_ip(request), CF_EDGE)
        self.assertIsNone(InternalServiceAuth().authenticate(request))


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class InternalServiceAllowlistEntryTest(TestCase):
    @override_settings(INTERNAL_SERVICE_ALLOWED_IPS=[f"::ffff:{LOBBY_EGRESS}"])
    def test_ipv4_mapped_allowlist_entry_matches_mapped_peer(self) -> None:
        request = _auth_request(f"::ffff:{LOBBY_EGRESS}")
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))

    @override_settings(INTERNAL_SERVICE_ALLOWED_IPS=[LOBBY_EGRESS])
    def test_ipv4_allowlist_entry_matches_mapped_peer(self) -> None:
        request = _auth_request(f"::ffff:{LOBBY_EGRESS}")
        self.assertIsNotNone(InternalServiceAuth().authenticate(request))


@override_settings(
    INTERNAL_SERVICE_TOKEN=TOKEN,
    INTERNAL_SERVICE_ALLOWED_IPS=ALLOWED_WITH_LOBBY,
    INTERNAL_SERVICE_TRUSTED_PROXIES=TRUSTED_WITH_CLOUDFLARE,
)
class TrustingCdnRangesTest(TestCase):
    def test_worker_can_forge_an_allowlisted_hop(self) -> None:
        # Why nginx resolves CF-Connecting-IP rather than the backend
        # trusting Cloudflare's ranges.
        request = _auth_request(NGINX_PEER, f"{LOBBY_EGRESS}, {CF_WORKER}, {CF_EDGE}")
        self.assertEqual(_get_client_ip(request), LOBBY_EGRESS)
