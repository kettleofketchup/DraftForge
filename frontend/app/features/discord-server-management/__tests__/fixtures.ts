import {
  JobStatusSchema,
  ServerManagementConfigSchema,
  type JobStatus,
  type ServerManagementConfig,
} from '../schemas';

const GUILD = '100000000000000001';

export function configBody(
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  const missing = { status: 'missing', reason: 'not_set' };
  return {
    enabled: false,
    state: 'disabled',
    guild_id: GUILD,
    verified: true,
    stale: false,
    verified_at: '2026-11-29T12:00:00Z',
    admin_role: {
      id: null,
      name: 'DF Admin',
      origin: null,
      missing: false,
      permissions: ['VIEW_CHANNEL', 'CONNECT'],
    },
    staff_role: {
      id: null,
      name: 'DF Staff',
      origin: null,
      missing: false,
      permissions: ['VIEW_CHANNEL'],
    },
    categories: [],
    sync: {
      state: 'idle',
      generation: 0,
      requested_at: null,
      started_at: null,
      finished_at: null,
      summary: {},
    },
    role_members_preview: { linked: 2, unlinked: 1, unverified_link: 0 },
    setup: {
      verified_guild: { status: 'ok', reason: null },
      server_bits: missing,
      admin_role: missing,
      staff_role: missing,
      category: missing,
    },
    viewer: { can_manage: true },
    ...overrides,
  };
}

export function config(
  overrides: Record<string, unknown> = {},
): ServerManagementConfig {
  return ServerManagementConfigSchema.parse(configBody(overrides));
}

export function syncState(
  state: ServerManagementConfig['sync']['state'],
): ServerManagementConfig {
  return config({
    sync: {
      state,
      generation: 1,
      requested_at: null,
      started_at: null,
      finished_at: null,
      summary: {},
    },
  });
}

export function job(state: JobStatus['state']): JobStatus {
  return JobStatusSchema.parse({
    job_id: 'b1c4b6a2-0d39-4d5e-9b0b-0c2c3f1c0a11',
    kind: 'create',
    state,
    progress: null,
    total: null,
    error: null,
    moves: [],
    channels: [],
  });
}
