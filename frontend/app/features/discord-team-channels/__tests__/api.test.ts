import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import {
  createTeamChannels,
  getDiscordJob,
  getTeamChannels,
  getTournamentChannelAccess,
  moveTeamPlayers,
  removeTeamChannels,
} from '../api';
import { channels, job } from './fixtures';

const { get, post, del } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  del: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({
  default: { get, post, delete: del },
}));

const JOB_ID = 'b1c4b6a2-0d39-4d5e-9b0b-0c2c3f1c0a11';

beforeEach(() => vi.clearAllMocks());

describe('discord team channels api', () => {
  it('reads the tournament scope and parses the response', async () => {
    get.mockResolvedValue({ data: channels() });
    await expect(
      getTeamChannels({ kind: 'tournament', id: 7 }),
    ).resolves.toEqual(channels());
    expect(get).toHaveBeenCalledWith(
      '/discord/tournaments/7/discord-channels/',
    );
  });

  it('uses the event path for event scopes', async () => {
    get.mockResolvedValue({ data: { ...channels(), scope_kind: 'event' } });
    await getTeamChannels({ kind: 'event', id: 3 });
    expect(get).toHaveBeenCalledWith('/discord/events/3/discord-channels/');
  });

  it('rejects a malformed channel response', async () => {
    get.mockResolvedValue({ data: { ...channels(), teams: 'nope' } });
    await expect(
      getTeamChannels({ kind: 'tournament', id: 7 }),
    ).rejects.toBeInstanceOf(ZodError);
  });

  it('posts create, delete and move requests and returns the job id', async () => {
    post.mockResolvedValue({ data: { job_id: JOB_ID } });
    del.mockResolvedValue({ data: { job_id: JOB_ID } });
    const scope = { kind: 'event', id: 3 } as const;
    const body = { category_id: '100000000000000001', create_lobby: true };
    await expect(createTeamChannels(scope, body)).resolves.toEqual({
      job_id: JOB_ID,
    });
    expect(post).toHaveBeenCalledWith(
      '/discord/events/3/discord-channels/',
      body,
    );
    await removeTeamChannels(scope);
    expect(del).toHaveBeenCalledWith('/discord/events/3/discord-channels/');
    await moveTeamPlayers(scope, 'to_lobby');
    expect(post).toHaveBeenLastCalledWith(
      '/discord/events/3/discord-channels/move/',
      { direction: 'to_lobby' },
    );
  });

  it('rejects an accepted body without a job id', async () => {
    post.mockResolvedValue({ data: {} });
    await expect(
      moveTeamPlayers({ kind: 'tournament', id: 7 }, 'to_teams'),
    ).rejects.toBeInstanceOf(ZodError);
  });

  it('parses job status', async () => {
    get.mockResolvedValue({ data: job('partial') });
    await expect(getDiscordJob(JOB_ID)).resolves.toEqual(job('partial'));
    expect(get).toHaveBeenCalledWith(`/discord/discord-jobs/${JOB_ID}/`);
  });

  it('reads only the channel flags from the tournament viewer endpoint', async () => {
    get.mockResolvedValue({
      data: {
        can_edit_tournament: false,
        discord_management_enabled: true,
        can_manage_discord_channels: true,
      },
    });
    await expect(getTournamentChannelAccess(7)).resolves.toEqual({
      discord_management_enabled: true,
      can_manage_discord_channels: true,
    });
    expect(get).toHaveBeenCalledWith('/tournaments/7/viewer/');
  });

  it('does not invent channel access when the viewer flags are missing', async () => {
    get.mockResolvedValue({ data: { can_edit_tournament: true } });
    await expect(getTournamentChannelAccess(7)).rejects.toBeInstanceOf(
      ZodError,
    );
  });
});
