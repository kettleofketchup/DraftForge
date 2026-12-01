"""Test-only fake outbound transport for the org API connection E2E fixtures.

This is process-local test patching. ``install_fake_transport`` swaps the
safe-transport entry points the pull, push, test and promotion callers
imported for a fake that answers only the synthetic ``.test`` origins in
tests.data.org_api_connections. Every other destination still goes through
the real safe transport. It also makes the internal sweep endpoints skip the
fixture orgs, so only ``drive_connection_work`` steps their runs and
deliveries and the beat sweep cannot race the spec's assertions. It refuses
to install outside the test environment, and nothing persisted on a
connection selects it, so production cannot reach it through a request body
or org config.

The fake keeps the real URL canonicalization and credential rendering: an
unsafe URL or a credential bound to another origin fails exactly as it would
against the network.
"""

import base64
import hashlib
import json
import threading
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from types import ModuleType
from typing import Any, Final
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework.test import APIClient

from common.game import GameType
from common.safe_http.client import _render, canonical_url
from common.safe_http.origin import canonical_origin
from common.safe_http.permit import CHALLENGE_PATH, OutboundPermit, check_permit
from common.safe_http.types import (
    SafeHttpRawResponse,
    SafeHttpRequest,
    SafeHttpResponse,
)
from common.utils import isTestEnvironment
from org.api_connections import (
    consent_challenges,
    internal_views,
    orchestration,
    pull,
    push,
    views,
)
from org.api_connections.consent import connection_origin
from org.api_connections.consent_limits import destination_keys
from org.api_connections.orchestration import step_delivery, step_run
from org.api_connections.push import acquire_delivery_lease
from org.api_connections.runs import ACTIVE_STATES, acquire_lease
from org.integration import adaptor_client
from org.mmr import set_org_mmr
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiMmrDelivery,
    OrgApiRunCheckpoint,
    OrgApiSyncRun,
    OrgUser,
)
from org.models_api_consent import OPEN_CHALLENGE_STATES
from tests.data.org_api_connections import (
    API_CONNECTIONS_ORGS,
    FAKE_GOOD_CREDENTIAL,
    FAKE_ORIGINS,
    FAKE_PULL_PATH,
    FAKE_PULL_ROWS,
)

TEST_KEY_ID: Final[str] = "e2e-fixture"
CALL_LOG_LIMIT: Final[int] = 200
CHALLENGE_AGE: Final[timedelta] = timedelta(days=1, minutes=1)

_TARGETS: Final[tuple[tuple[ModuleType, str], ...]] = (
    (pull, "request_json"),
    (push, "request_json"),
    (orchestration, "request_json"),
    (orchestration, "request_bytes"),
    (adaptor_client, "request_bytes"),
    (consent_challenges, "request_bytes"),
)

FIXTURE_ORG_IDS: Final[frozenset[int]] = frozenset(
    org.pk for org in API_CONNECTIONS_ORGS if org.pk is not None
)

_RESOLVER_TARGETS: Final[tuple[tuple[ModuleType, str], ...]] = (
    (consent_challenges, "public_origin"),
)

_SWEEP_TARGETS: Final[tuple[str, ...]] = (
    "claim_work",
    "promotion_due",
    "step_promotion",
)

_FAKE_ORIGINS: Final[frozenset[str]] = frozenset(
    canonical_origin(origin) for origin in FAKE_ORIGINS
)

_lock = threading.Lock()
_originals: dict[tuple[str, str], Callable[..., Any]] = {}
_saved_key_ring: str | None = None
_calls: list[dict[str, Any]] = []
_challenges: dict[str, str] = {}
_keys: dict[int, str] = {}


class FakeTransportUnavailable(RuntimeError):
    pass


def _require_test_environment() -> None:
    if not isTestEnvironment():
        raise FakeTransportUnavailable("fake transport is test-only")


def fixture_key_ring() -> str:
    """A deterministic synthetic key ring; never a deployment key."""
    key = hashlib.sha256(b"draftforge-e2e-org-api-connections").digest()
    return json.dumps([{"id": TEST_KEY_ID, "key": base64.b64encode(key).decode()}])


def _record(request: SafeHttpRequest, url: str, status: int) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "method": request.method,
        "host": urlsplit(url).hostname,
        "path": urlsplit(url).path,
        "status": status,
    }
    if request.body is not None and request.method == "POST":
        entries = request.body.get("entries")
        if isinstance(entries, list):
            entry["mmrs"] = [
                item.get("mmr") for item in entries if isinstance(item, dict)
            ]
    with _lock:
        _calls.append(entry)
        del _calls[:-CALL_LOG_LIMIT]
    return entry


def _answer(request: SafeHttpRequest, url: str) -> tuple[int, Any]:
    _render(request, url)
    if request.auth != "none" and request.credential != FAKE_GOOD_CREDENTIAL:
        return 401, {"error": "unauthorized"}
    path = urlsplit(url).path
    if request.method == "POST" and path == CHALLENGE_PATH and request.body:
        with _lock:
            _challenges[str(request.body["connection_ref"])] = str(
                request.body["challenge"]
            )
        return 202, None
    if request.method == "GET" and path.endswith("/health"):
        return 200, {"status": "ok"}
    if request.method == "GET" and path == FAKE_PULL_PATH:
        return 200, {"players": [dict(row) for row in FAKE_PULL_ROWS]}
    if request.method == "POST" and path.startswith("/api/v1/organizations/"):
        return 200, {"delivery_id": request.idempotency_key, "status": "applied"}
    return 404, {"error": "not_found"}


def _fake(original: Callable[..., Any], raw: bool) -> Callable[..., Any]:
    def send(
        request: SafeHttpRequest,
        *,
        permit: OutboundPermit,
        deadline: float,
        max_bytes: int = 0,
    ) -> Any:
        url = canonical_url(request.url)
        check_permit(permit, url)
        if canonical_origin(url) not in _FAKE_ORIGINS:
            kwargs = {"deadline": deadline, "permit": permit}
            if max_bytes:
                kwargs["max_bytes"] = max_bytes
            return original(request, **kwargs)
        status, data = _answer(request, url)
        _record(request, url, status)
        if raw:
            return SafeHttpRawResponse(
                status=status, body=json.dumps(data).encode(), retry_after=None
            )
        return SafeHttpResponse(
            status=status, data=data, bytes_received=len(json.dumps(data))
        )

    send.fake_transport = True  # type: ignore[attr-defined]
    return send


def _fake_resolver(original: Callable[[str], str]) -> Callable[[str], str]:
    def resolve(url: str) -> str:
        origin = canonical_origin(canonical_url(url))
        return origin if origin in _FAKE_ORIGINS else original(url)

    resolve.fake_transport = True  # type: ignore[attr-defined]
    return resolve


def _capture_key(original: Callable[..., Any]) -> Callable[..., Any]:
    def issue(*args: Any, **kwargs: Any) -> Any:
        token, raw = original(*args, **kwargs)
        if token.organization_id in FIXTURE_ORG_IDS:
            with _lock:
                _keys[token.connection_id] = raw
        return token, raw

    issue.fake_transport = True  # type: ignore[attr-defined]
    return issue


def install_fake_transport() -> None:
    """Route the synthetic origins to the fake; idempotent, test-only."""
    global _saved_key_ring
    _require_test_environment()
    with _lock:
        if not getattr(views.issue_connection_key, "fake_transport", False):
            _originals[(views.__name__, "issue_connection_key")] = (
                views.issue_connection_key
            )
            views.issue_connection_key = _capture_key(views.issue_connection_key)
        for module, name in _RESOLVER_TARGETS:
            current = getattr(module, name)
            if getattr(current, "fake_transport", False):
                continue
            _originals[(module.__name__, name)] = current
            setattr(module, name, _fake_resolver(current))
        for module, name in _TARGETS:
            current = getattr(module, name)
            if getattr(current, "fake_transport", False):
                continue
            _originals[(module.__name__, name)] = current
            setattr(module, name, _fake(current, raw=name == "request_bytes"))
        for name in _SWEEP_TARGETS:
            current = getattr(internal_views, name)
            if getattr(current, "fake_transport", False):
                continue
            _originals[(internal_views.__name__, name)] = current
            skipping = partial(current, skip_org_ids=FIXTURE_ORG_IDS)
            skipping.fake_transport = True  # type: ignore[attr-defined]
            setattr(internal_views, name, skipping)
        if not settings.ORG_API_CREDENTIAL_KEYS and _saved_key_ring is None:
            _saved_key_ring = settings.ORG_API_CREDENTIAL_KEYS
            settings.ORG_API_CREDENTIAL_KEYS = fixture_key_ring()


def uninstall_fake_transport() -> None:
    """Put the real transport and the original key ring setting back."""
    global _saved_key_ring
    with _lock:
        for module, name in (
            *_TARGETS,
            *_RESOLVER_TARGETS,
            (views, "issue_connection_key"),
        ):
            original = _originals.pop((module.__name__, name), None)
            if original is not None:
                setattr(module, name, original)
        for name in _SWEEP_TARGETS:
            original = _originals.pop((internal_views.__name__, name), None)
            if original is not None:
                setattr(internal_views, name, original)
        if _saved_key_ring is not None:
            settings.ORG_API_CREDENTIAL_KEYS = _saved_key_ring
            _saved_key_ring = None
        _calls.clear()
        _challenges.clear()
        _keys.clear()


def fake_consent_challenge(connection_ref: str) -> str | None:
    """The last challenge a fixture origin received, so a spec can answer it."""
    _require_test_environment()
    with _lock:
        return _challenges.get(connection_ref)


def fake_transport_installed() -> bool:
    return all(
        getattr(getattr(module, name), "fake_transport", False)
        for module, name in (*_TARGETS, *_RESOLVER_TARGETS)
    ) and all(
        getattr(getattr(internal_views, name), "fake_transport", False)
        for name in _SWEEP_TARGETS
    )


def fake_calls() -> list[dict[str, Any]]:
    _require_test_environment()
    with _lock:
        return [dict(call) for call in _calls]


def clear_fake_calls() -> None:
    with _lock:
        _calls.clear()
        _challenges.clear()
        _keys.clear()


def drive_connection_work(
    org_ids: list[int],
    *,
    edit_after_stage: tuple[int, int] | None = None,
    max_steps: int = 200,
) -> dict[str, Any]:
    """Run the due runs and deliveries of ``org_ids`` through the real step
    services, without waiting for the beat sweep. Other orgs' work is untouched.

    ``edit_after_stage`` is (user pk, MMR): once a pull run has staged its
    targets, that member's MMR is edited before the commit step, so the run
    reports a deterministic revision conflict.
    """
    _require_test_environment()
    install_fake_transport()
    steps = 0
    runs: dict[str, str] = {}
    deliveries: dict[str, str] = {}
    pending_edit = edit_after_stage
    while steps < max_steps:
        now = timezone.now()
        progressed = False
        run_ids = list(
            OrgApiSyncRun.objects.filter(
                organization_id__in=org_ids, state__in=ACTIVE_STATES
            )
            .filter(Q(lease_token__isnull=True) | Q(lease_expires_at__lte=now))
            .order_by("created_at")
            .values_list("pk", flat=True)
        )
        for run_id in run_ids:
            fence = acquire_lease(run_id, now=now)
            while fence is not None and steps < max_steps:
                result = step_run(run_id, fence=fence)
                steps += 1
                progressed = True
                runs[str(run_id)] = result.state
                if (
                    pending_edit is not None
                    and result.continuation
                    and OrgApiRunCheckpoint.objects.filter(
                        run_id=run_id, phase="commit"
                    ).exists()
                ):
                    _edit_member_mmr(run_id, *pending_edit)
                    pending_edit = None
                fence = result.fence if result.continuation else None
        delivery_ids = list(
            OrgApiMmrDelivery.objects.filter(connection__organization_id__in=org_ids)
            .filter(
                Q(state__in=("pending", "retry"), due_at__lte=now)
                | Q(state="in_flight", lease_expires_at__lte=now)
            )
            .order_by("due_at", "pk")
            .values_list("delivery_id", flat=True)
        )
        for delivery_id in delivery_ids:
            if steps >= max_steps:
                break
            fence = acquire_delivery_lease(delivery_id, now=now)
            if fence is None:
                continue
            result = step_delivery(delivery_id, fence=fence)
            steps += 1
            progressed = True
            deliveries[str(delivery_id)] = result.state
        if not progressed:
            break
    return {"steps": steps, "runs": runs, "deliveries": deliveries}


def _edit_member_mmr(run_id: Any, user_pk: int, mmr: int) -> None:
    run = OrgApiSyncRun.objects.get(pk=run_id)
    member = OrgUser.objects.nocache().get(
        organization_id=run.organization_id, user_id=user_pk
    )
    set_org_mmr(member, GameType.DOTA2, mmr, mark_verified=False)


def _step_consent_challenges(connection: OrgApiConnection) -> None:
    now = timezone.now()
    run_ids = OrgApiSyncRun.objects.filter(
        connection=connection,
        kind=OrgApiSyncRun.Kind.CONSENT_CHALLENGE,
        state__in=ACTIVE_STATES,
    ).values_list("pk", flat=True)
    for run_id in list(run_ids):
        fence = acquire_lease(run_id, now=now)
        while fence is not None:
            result = step_run(run_id, fence=fence)
            fence = result.fence if result.continuation else None


def _age_consumed_challenges(org_ids: frozenset[int]) -> None:
    """Move answered fixture challenges past the cooldowns so a spec can re-request."""
    aged = timezone.now() - CHALLENGE_AGE
    OrgApiConsentChallenge.objects.filter(
        organization_id__in=org_ids, state="consumed"
    ).update(sent_at=aged, created_at=aged)
    OrgApiConsentOriginBudget.objects.filter(key__in=fixture_destination_keys()).update(
        last_sent_at=None
    )


def fixture_destination_keys() -> list[str]:
    return sorted({key for origin in FAKE_ORIGINS for key in destination_keys(origin)})


def consent_fixture_connection(
    connection: OrgApiConnection, capabilities: list[str]
) -> None:
    """Drive admission and the challenge, then send the stub's proof to the real hello route.

    The proof and the connection key stay in this process; nothing is returned.
    """
    _require_test_environment()
    if (
        connection.organization_id not in FIXTURE_ORG_IDS
        or connection_origin(connection) not in _FAKE_ORIGINS
    ):
        raise FakeTransportUnavailable("not a fixture destination")
    install_fake_transport()
    org_id = connection.organization_id
    manager = APIClient(HTTP_HOST="localhost")
    manager.force_authenticate(connection.created_by)
    base = f"/api/organizations/{org_id}/api-connections/{connection.pk}/"
    with _lock:
        key = _keys.get(connection.pk)
    if key is None:
        if manager.post(base + "issue-key/", {}, format="json").status_code != 201:
            raise FakeTransportUnavailable("fixture key unavailable")
        with _lock:
            key = _keys[connection.pk]
    connection.refresh_from_db()
    challenge = connection.consent_challenges.filter(
        state__in=OPEN_CHALLENGE_STATES
    ).first()
    if challenge is None:
        requested = manager.post(
            base + "consent-challenge/",
            {
                "config_version": connection.config_version,
                "capabilities": capabilities,
            },
            format="json",
        )
        if requested.status_code != 202:
            raise FakeTransportUnavailable(
                f"fixture challenge refused: {requested.status_code}"
            )
        challenge = connection.consent_challenges.get(state__in=OPEN_CHALLENGE_STATES)
    _step_consent_challenges(connection)
    proof = fake_consent_challenge(connection.public_ref)
    if proof is None:
        raise FakeTransportUnavailable("fixture challenge not delivered")
    hello = APIClient(HTTP_HOST="localhost").post(
        f"/api/organizations/{org_id}/integration/v1/consent/",
        {
            "type": "draftforge.consent",
            "version": 1,
            "challenge": proof,
            "connection_ref": connection.public_ref,
            "capabilities": challenge.capabilities,
        },
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {key}",
    )
    with _lock:
        _challenges.pop(connection.public_ref, None)
    if hello.status_code != 200:
        raise FakeTransportUnavailable(f"fixture hello refused: {hello.status_code}")
    _age_consumed_challenges(FIXTURE_ORG_IDS)
