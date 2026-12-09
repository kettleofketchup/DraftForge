import type { FieldErrors } from 'react-hook-form';
import type { SectionStatus } from '~/components/patterns/FormTabsList';
import type { OrgFeatureAccess } from '~/features/org-features';
import type { ApiConnection, ConnectionForm } from './connectionSchemas';

export type ConnectionSectionValue =
  | 'general'
  | 'inbound'
  | 'push'
  | 'pull'
  | 'promotion'
  | 'dm_delivery'
  | 'runs'
  | 'recovery';

export interface ConnectionSectionMeta {
  value: ConnectionSectionValue;
  label: string;
  group: 'Connection' | 'Directions' | 'Activity';
  status?: SectionStatus;
  invalid?: boolean;
}

const sectionOrder: ConnectionSectionValue[] = [
  'general',
  'inbound',
  'push',
  'pull',
  'promotion',
  'dm_delivery',
  'runs',
  'recovery',
];

const fieldOwners = {
  name: ['general'],
  enabled: ['general'],
  outbound_base_url: ['general'],
  outbound_auth: ['general'],
  credential_action: ['general'],
  outbound_credential: ['general'],
  inbound_enabled: ['inbound'],
  operations: ['inbound'],
  mmr_push_enabled: ['push'],
  push: ['push'],
  mmr_pull_enabled: ['pull'],
  pull: ['pull'],
  interval_minutes: ['pull'],
  overwrite_policy: ['pull'],
  mark_verified: ['pull'],
  promotion_push_enabled: ['promotion'],
  dm_delivery_enabled: ['dm_delivery'],
  dm: ['dm_delivery'],
  game_type: ['push', 'pull'],
} satisfies Record<keyof ConnectionForm, ConnectionSectionValue[]>;

export function invalidConnectionSections(
  errors: FieldErrors<ConnectionForm>,
): ConnectionSectionValue[] {
  const invalid = new Set<ConnectionSectionValue>();
  for (const field of Object.keys(fieldOwners) as (keyof ConnectionForm)[]) {
    if (errors[field]) {
      for (const section of fieldOwners[field]) invalid.add(section);
    }
  }
  return sectionOrder.filter((section) => invalid.has(section));
}

export function connectionSectionItems({
  saved,
  draft,
  access,
  creating,
  revealed,
  errors,
  bindingsDirty = false,
}: {
  saved: ApiConnection | null;
  draft: ConnectionForm;
  access: OrgFeatureAccess;
  creating: boolean;
  revealed: ReadonlySet<ConnectionSectionValue>;
  errors: FieldErrors<ConnectionForm>;
  bindingsDirty?: boolean;
}): ConnectionSectionMeta[] {
  const invalid = new Set(invalidConnectionSections(errors));
  const section = (
    value: ConnectionSectionValue,
    label: string,
    group: ConnectionSectionMeta['group'],
    status: SectionStatus | undefined,
  ): ConnectionSectionMeta => ({
    value,
    label,
    group,
    invalid: invalid.has(value),
    status,
  });
  const on: SectionStatus = { tone: 'on', label: 'On' };
  const off: SectionStatus = { tone: 'off', label: 'Off' };
  const locked: SectionStatus = { tone: 'locked', label: 'Locked' };
  const direction = (enabled: boolean, unlocked: boolean): SectionStatus =>
    !unlocked ? locked : enabled ? on : off;

  const general = saved?.archived_at
    ? { tone: 'off' as const, label: 'Archived' }
    : saved?.last_error_code
      ? { tone: 'error' as const, label: 'Error' }
      : draft.enabled
        ? on
        : off;
  const hasKey =
    saved?.inbound_credentials.some((key) => !key.revoked_at) ?? false;
  const inbound = !draft.inbound_enabled
    ? off
    : !hasKey
      ? { tone: 'warning' as const, label: 'No key' }
      : draft.operations.length === 0
        ? { tone: 'warning' as const, label: 'No grants' }
        : on;
  const pull = direction(draft.mmr_pull_enabled, access.mmrSyncEnabled);
  const promotion =
    !access.promotionEnabled ||
    draft.promotion_push_enabled ||
    !saved?.promotion_stream
      ? direction(draft.promotion_push_enabled, access.promotionEnabled)
      : { tone: 'off' as const, label: 'Stream owner' };
  const runState = saved?.last_run_summary?.state;
  const runs: SectionStatus | undefined =
    runState === 'failed'
      ? { tone: 'error', label: 'Failed' }
      : runState === 'queued' || runState === 'running'
        ? { tone: 'on', label: 'Running' }
        : undefined;

  const shown = (
    value: ConnectionSectionValue,
    ...signals: unknown[]
  ): boolean => revealed.has(value) || signals.some(Boolean);
  const items: ConnectionSectionMeta[] = [
    section('general', 'General', 'Connection', general),
    section('inbound', 'Inbound access', 'Directions', inbound),
  ];
  if (
    shown(
      'push',
      access.mmrSyncEnabled,
      saved?.mmr_push_enabled,
      draft.mmr_push_enabled,
    )
  ) {
    items.push(
      section(
        'push',
        'MMR push',
        'Directions',
        direction(draft.mmr_push_enabled, access.mmrSyncEnabled),
      ),
    );
  }
  if (
    shown(
      'pull',
      access.mmrSyncEnabled,
      saved?.mmr_pull_enabled,
      draft.mmr_pull_enabled,
    )
  ) {
    items.push(
      section(
        'pull',
        'MMR pull',
        'Directions',
        pull === on && draft.interval_minutes === null
          ? { tone: 'on', label: 'On · manual' }
          : pull,
      ),
    );
  }
  if (
    shown(
      'promotion',
      access.promotionEnabled,
      saved?.promotion_push_enabled,
      draft.promotion_push_enabled,
      saved?.promotion_stream,
      bindingsDirty,
    )
  ) {
    items.push(section('promotion', 'Promotion push', 'Directions', promotion));
  }
  if (
    shown(
      'dm_delivery',
      access.dmDeliveryEnabled,
      saved?.dm_delivery_enabled,
      draft.dm_delivery_enabled,
    )
  ) {
    items.push(
      section(
        'dm_delivery',
        'DM delivery',
        'Directions',
        direction(draft.dm_delivery_enabled, access.dmDeliveryEnabled),
      ),
    );
  }
  if (!creating && saved) {
    items.push(section('runs', 'Run history', 'Activity', runs));
    items.push({
      value: 'recovery',
      label: 'Delivery recovery',
      group: 'Activity',
      invalid: false,
    });
  }
  return items;
}
