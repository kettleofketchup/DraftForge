import type { FieldErrors } from 'react-hook-form';
import { describe, expect, it } from 'vitest';
import type { OrgFeatureAccess } from '~/features/org-features';
import {
  connectionFormDefaults,
  type ConnectionForm,
  type RunState,
} from '../connectionSchemas';
import * as policy from '../connectionSections';
import {
  apiConnection,
  connectionCredential,
  connectionRun,
} from './connectionFixtures';

const access: OrgFeatureAccess = {
  settled: true,
  viewerPk: 9,
  canUsePromotion: true,
  canManageTemplates: true,
  canManagePromoters: true,
  canViewContributions: true,
  canViewContributors: true,
  canManageContributions: true,
  canViewConduct: true,
  canViewOwnConduct: true,
  canViewConductDetails: true,
  canManageConduct: true,
  mmrSyncEnabled: true,
  canUseMmrSync: true,
  promotionEnabled: true,
  canUseApiTokens: true,
  standingTracks: [],
};

type Input = Parameters<typeof policy.connectionSectionItems>[0];
function items(overrides: Partial<Input> = {}) {
  return policy.connectionSectionItems({
    saved: apiConnection(),
    draft: connectionFormDefaults(),
    access,
    creating: false,
    revealed: new Set(),
    errors: {},
    ...overrides,
  });
}
function status(
  section: policy.ConnectionSectionValue,
  overrides: Partial<Input> = {},
) {
  return items(overrides).find((item) => item.value === section)?.status;
}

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
  survey_push_enabled: ['surveys'],
  survey_push_config: ['surveys'],
  game_type: ['push', 'pull'],
} satisfies Record<keyof ConnectionForm, policy.ConnectionSectionValue[]>;

describe('connection section policy', () => {
  it.each([
    [
      { archived_at: '2026-11-20', last_error_code: 'failed' },
      true,
      'off',
      'Archived',
    ],
    [{ last_error_code: 'failed' }, true, 'error', 'Error'],
    [{}, true, 'on', 'On'],
    [{}, false, 'off', 'Off'],
  ] as const)(
    'general precedence %j enabled=%s',
    (saved, enabled, tone, label) => {
      expect(
        status('general', {
          saved: apiConnection(saved),
          draft: { ...connectionFormDefaults(), enabled },
        }),
      ).toEqual({ tone, label });
    },
  );

  it.each([
    [false, [], [], 'off', 'Off'],
    [true, [], [], 'warning', 'No key'],
    [
      true,
      [connectionCredential({ revoked_at: '2026-11-21' })],
      ['mmr:read'],
      'warning',
      'No key',
    ],
    [true, [connectionCredential()], [], 'warning', 'No grants'],
    [true, [connectionCredential()], ['mmr:read'], 'on', 'On'],
  ] as const)(
    'inbound precedence enabled=%s credentials=%j grants=%j',
    (enabled, credentials, operations, tone, label) => {
      expect(
        status('inbound', {
          saved: apiConnection({ inbound_credentials: [...credentials] }),
          draft: {
            ...connectionFormDefaults(),
            inbound_enabled: enabled,
            operations: [...operations],
          },
        }),
      ).toEqual({ tone, label });
    },
  );

  it.each([
    [false, false, 'locked', 'Locked'],
    [true, false, 'off', 'Off'],
    [true, true, 'on', 'On'],
  ] as const)(
    'survey push is always listed; export available=%s enabled=%s',
    (available, enabled, tone, label) => {
      const input = {
        saved: apiConnection({ survey_export_available: available }),
        draft: { ...connectionFormDefaults(), survey_push_enabled: enabled },
        access: { ...access, mmrSyncEnabled: false, promotionEnabled: false },
      };
      expect(items(input).map((item) => item.value)).toContain('surveys');
      expect(status('surveys', input)).toEqual({ tone, label });
    },
  );

  it.each(['push', 'pull', 'promotion'] as const)(
    '%s uses feature OR saved OR draft OR revealed visibility',
    (section) => {
      const feature =
        section === 'promotion' ? 'promotionEnabled' : 'mmrSyncEnabled';
      const field =
        section === 'promotion'
          ? 'promotion_push_enabled'
          : `mmr_${section}_enabled`;
      const locked = { ...access, [feature]: false };
      expect(status(section)).toEqual({ tone: 'off', label: 'Off' });
      expect(items({ access: locked }).map((item) => item.value)).not.toContain(
        section,
      );
      for (const signal of [
        { saved: apiConnection({ [field]: true }) },
        { draft: { ...connectionFormDefaults(), [field]: true } },
        { revealed: new Set<policy.ConnectionSectionValue>([section]) },
      ]) {
        expect(status(section, { access: locked, ...signal })).toEqual({
          tone: 'locked',
          label: 'Locked',
        });
      }
      expect(
        status(section, {
          draft: {
            ...connectionFormDefaults(),
            [field]: true,
            interval_minutes: 30,
          },
        }),
      ).toEqual({ tone: 'on', label: 'On' });
    },
  );

  it('labels an enabled unscheduled pull as manual', () => {
    expect(
      status('pull', {
        draft: { ...connectionFormDefaults(), mmr_pull_enabled: true },
      }),
    ).toEqual({ tone: 'on', label: 'On · manual' });
  });

  it('retains stream ownership while off or locked', () => {
    const saved = apiConnection({ promotion_stream: true });
    expect(status('promotion', { saved })).toEqual({
      tone: 'off',
      label: 'Stream owner',
    });
    expect(
      status('promotion', {
        saved,
        access: { ...access, promotionEnabled: false },
      }),
    ).toEqual({ tone: 'locked', label: 'Locked' });
  });

  it('keeps promotion reachable for a binding draft without unlocking it', () => {
    expect(
      status('promotion', {
        bindingsDirty: true,
        access: { ...access, promotionEnabled: false },
      }),
    ).toEqual({ tone: 'locked', label: 'Locked' });
  });

  it.each([
    ['queued', { tone: 'on', label: 'Running' }],
    ['running', { tone: 'on', label: 'Running' }],
    ['failed', { tone: 'error', label: 'Failed' }],
    ['partial', undefined],
    ['succeeded', undefined],
    ['canceled', undefined],
  ] satisfies [RunState, unknown][])('maps run state %s', (state, expected) => {
    const run = connectionRun({ state });
    expect(
      status('runs', {
        saved: apiConnection({ last_run_summary: { ...run, run_id: run.id } }),
      }),
    ).toEqual(expected);
  });

  it.each([
    { saved: null, creating: true },
    { saved: apiConnection(), creating: true },
    { saved: null, creating: false },
  ])('excludes Activity unless a saved editor exists %j', (input) => {
    expect(items(input).filter((item) => item.group === 'Activity')).toEqual(
      [],
    );
  });

  it('keeps recovery for saved connections even without any outbound direction or destination', () => {
    expect(items().filter((item) => item.group === 'Activity')).toEqual([
      {
        value: 'runs',
        label: 'Run history',
        group: 'Activity',
        invalid: false,
        status: undefined,
      },
      {
        value: 'recovery',
        label: 'Delivery recovery',
        group: 'Activity',
        invalid: false,
      },
    ]);
  });

  it.each(Object.entries(fieldOwners))(
    'routes %s validation to its editable panels',
    (field, expected) => {
      const errors = {
        [field]: { type: 'custom', message: 'Invalid' },
      } as FieldErrors<ConnectionForm>;
      expect(policy.invalidConnectionSections(errors)).toEqual(expected);
      expect(
        items({ errors })
          .filter((item) => item.invalid)
          .map((item) => item.value),
      ).toEqual(expected);
    },
  );

  it('orders and deduplicates nested errors without treating root errors as a section', () => {
    expect(
      policy.invalidConnectionSections({
        pull: { path: { type: 'custom', message: 'Invalid' } },
        game_type: { type: 'custom' },
        name: { type: 'custom' },
        root: { server: { type: 'server', message: 'Global error' } },
      }),
    ).toEqual(['general', 'push', 'pull']);
    expect(
      policy.invalidConnectionSections({
        root: { type: 'server', message: 'Global error' },
      } as FieldErrors<ConnectionForm>),
    ).toEqual([]);
  });

  it('does not reveal hidden errors before the caller requests it', () => {
    const input = {
      access: { ...access, mmrSyncEnabled: false },
      errors: { game_type: { type: 'custom' } },
    };
    expect(items(input).map((item) => item.value)).not.toContain('pull');
    expect(
      items({ ...input, revealed: new Set(['push', 'pull']) })
        .filter((item) => item.invalid)
        .map((item) => item.value),
    ).toEqual(['push', 'pull']);
  });
});
