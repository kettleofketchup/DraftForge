import { AxiosError, AxiosHeaders } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { get, post, patch, del } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
}));

vi.mock('~/components/api/axios', () => ({
  default: { get, post, patch, delete: del },
}));

import {
  ConfirmRequiredError,
  getDiscordJob,
  getServerManagement,
  getTeamChannels,
  getTournamentChannelContext,
  moveTeamMembers,
  removeCategory,
  serverManagementErrorOf,
  setDfRole,
  updateServerManagement,
} from '../api';
import { configBody } from './fixtures';

function axiosError(status: number, data: unknown): AxiosError {
  const headers = new AxiosHeaders();
  return new AxiosError('fail', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    statusText: '',
    data,
    headers,
    config: { headers },
  });
}

const ERROR = {
  detail: 'Confirm first',
  code: 'confirm_required',
  discord_code: null,
  retry_after: null,
  missing: null,
  channels: null,
  confirm: {
    existing_member_count: 12,
    bits_to_clear: null,
    excluded_channels: null,
    replaced_overwrites: null,
    unauthorized_bits: null,
  },
};

beforeEach(() => {
  for (const fn of [get, post, patch, del]) fn.mockReset();
});

describe('server management api', () => {
  it('parses the config', async () => {
    get.mockResolvedValue({ data: configBody() });
    const result = await getServerManagement(7);
    expect(get).toHaveBeenCalledWith(
      '/discord/organizations/7/server-management/',
    );
    expect(result.viewer.can_manage).toBe(true);
  });

  it('rejects a config missing viewer', async () => {
    const body = configBody();
    delete body.viewer;
    get.mockResolvedValue({ data: body });
    await expect(getServerManagement(7)).rejects.toBeInstanceOf(ZodError);
  });

  it('rejects a bad sync_state', async () => {
    const body = configBody();
    (body.sync as Record<string, unknown>).state = 'sleeping';
    get.mockResolvedValue({ data: body });
    await expect(getServerManagement(7)).rejects.toBeInstanceOf(ZodError);
  });

  it('rejects an unknown error code', () => {
    expect(() =>
      serverManagementErrorOf(axiosError(409, { ...ERROR, code: 'nope' })),
    ).toThrow(ZodError);
  });

  it('returns null for an error body without a code', () => {
    expect(
      serverManagementErrorOf(axiosError(403, { detail: 'Forbidden' })),
    ).toBeNull();
  });

  it('sends a complete patch with nulls for untouched fields', async () => {
    patch.mockResolvedValue({ data: configBody() });
    await updateServerManagement(7, { enabled: true });
    expect(patch).toHaveBeenCalledWith(
      '/discord/organizations/7/server-management/',
      {
        enabled: true,
        admin_role_name: null,
        staff_role_name: null,
        admin_permissions: null,
        staff_permissions: null,
      },
    );
  });

  it('turns 409 confirm_required into ConfirmRequiredError', async () => {
    post.mockRejectedValue(axiosError(409, ERROR));
    const err = await setDfRole(7, {
      which: 'staff',
      mode: 'adopt',
      role_id: '100000000000000009',
      clear_permissions: false,
      confirm: false,
    }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ConfirmRequiredError);
    expect((err as ConfirmRequiredError).confirm?.existing_member_count).toBe(
      12,
    );
    expect((err as ConfirmRequiredError).response.status).toBe(409);
  });

  it('rethrows other errors unchanged', async () => {
    const original = axiosError(409, { ...ERROR, code: 'stale_config' });
    patch.mockRejectedValue(original);
    await expect(updateServerManagement(7, {})).rejects.toBe(original);
  });

  it('removes a DF-created category channel only when asked', async () => {
    del.mockResolvedValue({ data: configBody() });
    await removeCategory(7, 3, true);
    expect(del).toHaveBeenCalledWith(
      '/discord/organizations/7/server-management/categories/3/',
      { params: { delete_channel: 'true' } },
    );
    await removeCategory(7, 3);
    expect(del).toHaveBeenLastCalledWith(
      '/discord/organizations/7/server-management/categories/3/',
      undefined,
    );
  });

  it('binds team channel scopes and jobs', async () => {
    get.mockResolvedValue({
      data: {
        scope_kind: 'event',
        scope_id: 4,
        enabled: true,
        can_manage: true,
        in_progress: false,
        category_id: null,
        lobby: null,
        categories: [],
        teams: [],
        records: [],
        job: null,
      },
    });
    await getTeamChannels({ kind: 'event', id: 4 });
    expect(get).toHaveBeenCalledWith('/discord/events/4/discord-channels/');

    post.mockResolvedValue({ data: { job_id: 'abc' } });
    await moveTeamMembers(
      { kind: 'tournament', id: 9 },
      { direction: 'to_lobby' },
    );
    expect(post).toHaveBeenCalledWith(
      '/discord/tournaments/9/discord-channels/move/',
      { direction: 'to_lobby' },
    );

    get.mockResolvedValue({ data: { job_id: 'abc', state: 'weird' } });
    await expect(getDiscordJob('abc')).rejects.toBeInstanceOf(ZodError);
  });
});

it('reads the owning org from the tournament detail instead of the viewing event', async () => {
  get.mockResolvedValue({ data: { organization_pk: 9, name: 'Cup' } });
  await expect(getTournamentChannelContext(77)).resolves.toEqual({
    organization_pk: 9,
  });
  expect(get).toHaveBeenCalledWith('/tournaments/77/');
  get.mockResolvedValue({ data: { organization_pk: '9' } });
  await expect(getTournamentChannelContext(77)).rejects.toBeInstanceOf(
    ZodError,
  );
});
