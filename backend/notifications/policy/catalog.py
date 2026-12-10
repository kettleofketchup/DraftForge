"""Effective catalogue: the registry with an org's policy applied. Pure, no queries."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from notifications.models import (
    Granularity,
    OrgNotificationPolicy,
    group_scope,
    type_scope,
)
from notifications.registry import (
    GROUPS,
    MESSAGE_TYPES,
    Audience,
    Channel,
)

if TYPE_CHECKING:
    from org.models import Organization

MEMBER_CHANNELS: frozenset[Channel] = frozenset({Channel.DM, Channel.EPHEMERAL})

# (organization id or None for global, scope) -> opted_out
PreferenceMap = Mapping[tuple[int | None, str], bool]


@dataclass(frozen=True, slots=True)
class EffectiveGroup:
    key: str
    label: str
    description: str
    opt_outable: bool
    essential_locked: bool


@dataclass(frozen=True, slots=True)
class EffectiveType:
    key: str
    group: str
    label: str
    description: str
    audience: Audience
    channels: tuple[Channel, ...]
    essential: bool
    essential_locked: bool
    urgent: bool
    opt_outable: bool


@dataclass(frozen=True, slots=True)
class EffectiveCatalog:
    groups: tuple[EffectiveGroup, ...]
    types: tuple[EffectiveType, ...]
    granularity: Granularity
    dm_fallback_ephemeral: bool
    has_policy: bool

    def group(self, key: str) -> EffectiveGroup:
        for g in self.groups:
            if g.key == key:
                return g
        raise KeyError(key)

    def type(self, key: str) -> EffectiveType:
        for t in self.types:
            if t.key == key:
                return t
        raise KeyError(key)

    def is_suppressed(self, key: str, prefs: PreferenceMap, org_id: int | None) -> bool:
        """Org type > org group > global type > global group > opted in."""
        message = self.type(key)
        if not message.opt_outable:
            return False
        use_types = self.granularity == Granularity.TYPE
        lookups: list[tuple[int | None, str]] = []
        for owner in (org_id, None) if org_id is not None else (None,):
            if use_types:
                lookups.append((owner, type_scope(message.key)))
            lookups.append((owner, group_scope(message.group)))
        for lookup in lookups:
            if lookup in prefs:
                return prefs[lookup]
        return False


def build_catalog(policy: OrgNotificationPolicy | None) -> EffectiveCatalog:
    if policy is None:
        opt_out = {g.key.value for g in GROUPS if g.opt_outable_default}
        essential = {m.key.value for m in MESSAGE_TYPES if m.essential_default}
        overrides: Mapping[str, Mapping[str, str]] = {}
    else:
        opt_out = set(policy.effective_opt_out_groups())
        essential = set(policy.effective_essential_keys())
        overrides = (
            policy.group_overrides if isinstance(policy.group_overrides, dict) else {}
        )

    groups: list[EffectiveGroup] = []
    group_opt_out: dict[str, bool] = {}
    for g in GROUPS:
        key = g.key.value
        override = overrides.get(key) or {}
        opt_outable = not g.essential_locked and key in opt_out
        group_opt_out[key] = opt_outable
        groups.append(
            EffectiveGroup(
                key=key,
                label=override.get("label") or g.label,
                description=override.get("description") or g.description,
                opt_outable=opt_outable,
                essential_locked=g.essential_locked,
            )
        )

    types: list[EffectiveType] = []
    for m in MESSAGE_TYPES:
        is_essential = m.essential_locked or m.key.value in essential
        member_facing = bool(MEMBER_CHANNELS.intersection(m.channels))
        types.append(
            EffectiveType(
                key=m.key.value,
                group=m.group.value,
                label=m.label,
                description=m.description,
                audience=m.audience,
                channels=m.channels,
                essential=is_essential,
                essential_locked=m.essential_locked,
                urgent=m.urgent,
                opt_outable=group_opt_out[m.group.value]
                and not is_essential
                and member_facing,
            )
        )

    return EffectiveCatalog(
        groups=tuple(groups),
        types=tuple(types),
        granularity=Granularity(policy.granularity) if policy else Granularity.GROUP,
        dm_fallback_ephemeral=policy.dm_fallback_ephemeral if policy else True,
        has_policy=policy is not None,
    )


def _org_id(organization: "Organization | int | None") -> int | None:
    if organization is None or isinstance(organization, int):
        return organization
    return organization.pk


def effective_catalog(organization: "Organization | int | None") -> EffectiveCatalog:
    """The catalogue for an org, read through cacheops. For read APIs."""
    org_id = _org_id(organization)
    policy = (
        OrgNotificationPolicy.objects.filter(organization_id=org_id).first()
        if org_id is not None
        else None
    )
    return build_catalog(policy)
