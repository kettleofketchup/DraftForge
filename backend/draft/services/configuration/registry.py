"""TEST-only fixture registry selection keyed by server-loaded subjects."""

from dataclasses import dataclass
from typing import Literal, get_args

from django.apps import apps
from django.conf import settings
from redis.exceptions import RedisError

from common.redis_client import get_redis_client
from common.redis_keys import namespaced_key
from draft.catalogs.fixture_profiles import FIXTURE_PROFILES, synthetic_registry
from draft.catalogs.registry import CatalogRegistry, get_registry
from draft.catalogs.validation import ConfigurationError
from telemetry.logging import get_logger

log = get_logger(__name__)

SubjectKind = Literal["defaults", "repeater", "event", "tournament", "game", "draft"]
MAX_LEASE_SECONDS = 86400
_MODELS: dict[str, str] = {
    "defaults": "events.OrgEventDefaults",
    "repeater": "events.EventRepeater",
    "event": "events.Event",
    "tournament": "tournament.Tournament",
    "game": "tournament.Game",
    "draft": "draft.HeroDraft",
}


@dataclass(frozen=True, slots=True)
class RegistrySubject:
    kind: SubjectKind
    pk: int

    def __post_init__(self) -> None:
        if self.kind not in get_args(SubjectKind):
            raise ValueError("Unknown registry subject kind.")
        if type(self.pk) is not int or self.pk < 1:
            raise TypeError("Registry subject primary key must be a positive integer.")


def fixture_bindings_enabled() -> bool:
    return bool(
        settings.TEST
        and not settings.RELEASE
        and settings.DEBUG
        and settings.NODE_ENV not in ("prod", "release")
    )


def fixture_binding_key(subject: RegistrySubject) -> str:
    return namespaced_key(
        f"herodraft-configuration-fixtures:{subject.kind}:{subject.pk}"
    )


def _unavailable(exc: RedisError) -> ConfigurationError:
    log.error(
        "fixture_registry_unavailable",
        system="herodraft",
        subsystem="configuration",
        error=type(exc).__name__,
    )
    return ConfigurationError(
        "fixture_registry_unavailable", "Fixture registry binding store is unavailable."
    )


def _missing() -> ConfigurationError:
    return ConfigurationError(
        "fixture_subject_missing", "Fixture registry subject does not exist."
    )


def _parent_ids(subject: RegistrySubject) -> list[RegistrySubject]:
    model = apps.get_model(_MODELS[subject.kind])
    if subject.kind == "draft":
        game_id = (
            model.objects.nocache()
            .filter(pk=subject.pk)
            .values_list("game_id", flat=True)
            .first()
        )
        if game_id is None:
            raise _missing()
        return [RegistrySubject(kind="game", pk=game_id)]
    if subject.kind == "game":
        rows = list(
            model.objects.nocache()
            .filter(pk=subject.pk)
            .values_list("tournament_id", flat=True)
        )
        if not rows:
            raise _missing()
        return (
            [] if rows[0] is None else [RegistrySubject(kind="tournament", pk=rows[0])]
        )
    if subject.kind == "tournament":
        if not model.objects.nocache().filter(pk=subject.pk).exists():
            raise _missing()
        event_ids = list(
            apps.get_model(_MODELS["event"])
            .objects.nocache()
            .filter(tournament_id=subject.pk)
            .values_list("pk", flat=True)[:2]
        )
        return [RegistrySubject(kind="event", pk=pk) for pk in event_ids]
    if subject.kind == "event":
        rows = list(
            model.objects.nocache()
            .filter(pk=subject.pk)
            .values_list("event_repeater_id", flat=True)
        )
        if not rows:
            raise _missing()
        return [] if rows[0] is None else [RegistrySubject(kind="repeater", pk=rows[0])]
    if not model.objects.nocache().filter(pk=subject.pk).exists():
        raise _missing()
    return []


def _ancestry(
    subject: RegistrySubject,
) -> tuple[list[RegistrySubject], list[RegistrySubject]]:
    chain = [subject]
    while True:
        parents = _parent_ids(chain[-1])
        if len(parents) > 1:
            ambiguous = list(parents)
            for parent in parents:
                ambiguous.extend(_parent_ids(parent))
            return chain, ambiguous
        if not parents:
            return chain, []
        chain.append(parents[0])


def _bound_profiles(subjects: list[RegistrySubject]) -> list[str | None]:
    try:
        return list(get_redis_client().mget([fixture_binding_key(s) for s in subjects]))
    except RedisError as exc:
        raise _unavailable(exc) from exc


def registry_for_subject(subject: RegistrySubject | None) -> CatalogRegistry:
    if subject is None or not fixture_bindings_enabled():
        return get_registry()
    chain, ambiguous = _ancestry(subject)
    profiles = _bound_profiles(chain + ambiguous)
    for profile in profiles[: len(chain)]:
        if profile is None:
            continue
        if profile not in FIXTURE_PROFILES:
            raise ConfigurationError(
                "fixture_binding_invalid", "Fixture registry binding is invalid."
            )
        return synthetic_registry(profile)
    if any(profile is not None for profile in profiles[len(chain) :]):
        raise ConfigurationError(
            "fixture_ancestry_ambiguous", "Fixture registry ancestry is ambiguous."
        )
    return get_registry()


def bind_fixture_subject(
    subject: RegistrySubject, profile: str, *, ttl_seconds: int = MAX_LEASE_SECONDS
) -> None:
    if not fixture_bindings_enabled():
        raise ConfigurationError(
            "fixture_registry_disabled",
            "Fixture registry bindings require test settings.",
        )
    if profile not in FIXTURE_PROFILES:
        raise ConfigurationError(
            "fixture_profile_unknown", "Unknown compiled fixture profile."
        )
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_LEASE_SECONDS:
        raise ConfigurationError(
            "fixture_lease_invalid",
            "Fixture lease must be between 1 second and 24 hours.",
        )
    _parent_ids(subject)
    try:
        get_redis_client().set(fixture_binding_key(subject), profile, ex=ttl_seconds)
    except RedisError as exc:
        raise _unavailable(exc) from exc


def unbind_fixture_subject(subject: RegistrySubject) -> None:
    if not fixture_bindings_enabled():
        return
    try:
        get_redis_client().delete(fixture_binding_key(subject))
    except RedisError as exc:
        raise _unavailable(exc) from exc
