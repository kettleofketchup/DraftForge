import { AxiosError, type AxiosResponse } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import { getTeamState } from '../api';
import { TeamStateSchema, withPeople } from '../schemas';
import { STATE_ID, stateBody } from './fixtures';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get } }));

type Body = Record<string, unknown>;
const clone = (): Body => JSON.parse(JSON.stringify(stateBody));
const mutations: [string, (b: Body) => unknown][] = [
  ['a non-UUID id', (b) => (b.id = '42')],
  ['an unknown schema version', (b) => (b.schema_version = 2)],
  ['a live view mode', (b) => (b.view_mode = 'live')],
  ['a missing payload field', (b) => delete (b.payload as Body).member_ids],
  [
    'a member without a recorded rating',
    (b) => delete ((b.payload as Body).draft_mmr_by_user_id as Body)['4'],
  ],
  [
    'a person without availability',
    (b) => delete ((b.people as Record<string, Body>)['2'] as Body).available,
  ],
];

describe('TeamStateSchema', () => {
  it('preserves identity, nulls and the recorded rating map', () => {
    const state = TeamStateSchema.parse(stateBody);
    expect(state.id).toBe(STATE_ID);
    expect(state.team_identity_id).toBe(1);
    expect(state.revision).toBe(7);
    expect(state.payload.placement).toBeNull();
    expect(state.payload.captain_id).toBe(2);
    expect(state.payload.draft_mmr_by_user_id).toEqual({
      '2': 4000,
      '3': 3500,
      '4': 3000,
      '13': 2000,
    });
    expect(state.people['13']).toEqual({ pk: 13, available: false });
    expect(state.people['4']).toMatchObject({ nickname: 'Member Four' });
  });

  it.each(mutations)('rejects %s', (_label, mutate) => {
    const body = clone();
    mutate(body);
    expect(() => TeamStateSchema.parse(body)).toThrow(ZodError);
  });

  it('withPeople keeps only the people the state references', () => {
    const { people, ...envelope } = TeamStateSchema.parse(stateBody);
    const state = withPeople(envelope, {
      ...people,
      '99': { pk: 99, available: false },
    });
    expect(Object.keys(state.people).sort()).toEqual(
      ['12', '13', '2', '3', '4', '5'].sort(),
    );
  });
});

describe('getTeamState', () => {
  beforeEach(() => {
    get.mockReset();
  });

  it('requests the state by id and parses it', async () => {
    get.mockResolvedValue({ data: stateBody });
    const state = await getTeamState(STATE_ID);
    expect(get).toHaveBeenCalledWith(`/team-states/${STATE_ID}/`);
    expect(state?.payload.name).toBe('Team North');
  });

  it('returns null for a missing or unreadable state', async () => {
    const notFound = new AxiosError(
      'nope',
      'ERR_BAD_REQUEST',
      undefined,
      undefined,
      {
        status: 404,
      } as AxiosResponse,
    );
    get.mockImplementation(async () => {
      throw notFound;
    });
    const state = await getTeamState(STATE_ID);
    expect(state).toBeNull();
  });

  it('rejects a malformed body with a ZodError', async () => {
    get.mockResolvedValue({ data: { ...stateBody, revision: 'seven' } });
    await expect(getTeamState(STATE_ID)).rejects.toBeInstanceOf(ZodError);
  });
});
