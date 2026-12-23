// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import {
  assignTeamDivision,
  createDivision,
  createSeason,
  decideTeam,
  deleteDivision,
  transitionSeason,
  updateDivision,
  updateSeason,
} from '../api';
import {
  seasonErrorMessage,
  useAssignDivision,
  useCreateSeason,
  useDecideTeam,
  useDivisionMutations,
  useTransitionSeason,
  useUpdateSeason,
} from '../mutations';
import { seasonKeys } from '../queryKeys';
import { seasonDetail, seasonTeam } from './fixtures';

vi.mock('../api', () => ({
  createSeason: vi.fn(),
  updateSeason: vi.fn(),
  transitionSeason: vi.fn(),
  decideTeam: vi.fn(),
  assignTeamDivision: vi.fn(),
  createDivision: vi.fn(),
  updateDivision: vi.fn(),
  deleteDivision: vi.fn(),
}));

const season = seasonDetail({ pk: 7, league_id: 3 });
const V = 5;

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  const invalidated = () => spy.mock.calls.map(([f]) => f?.queryKey);
  return { wrapper, invalidated };
}

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: V } as never });
  vi.mocked(createSeason).mockResolvedValue(season);
  vi.mocked(updateSeason).mockResolvedValue(season);
  vi.mocked(transitionSeason).mockResolvedValue(season);
  vi.mocked(decideTeam).mockResolvedValue(seasonTeam(1));
  vi.mocked(assignTeamDivision).mockResolvedValue(seasonTeam(1));
  vi.mocked(createDivision).mockResolvedValue(season.divisions[0]);
  vi.mocked(updateDivision).mockResolvedValue(season.divisions[0]);
  vi.mocked(deleteDivision).mockResolvedValue();
});

describe('season admin mutations', () => {
  it('useCreateSeason invalidates the league list only', async () => {
    const { wrapper, invalidated } = setup();
    const { result } = renderHook(() => useCreateSeason(3), { wrapper });
    await act(() => result.current.mutateAsync({} as never));
    expect(createSeason).toHaveBeenCalledWith(3, {});
    expect(invalidated()).toEqual([seasonKeys.list(V, 3)]);
  });

  it('useUpdateSeason invalidates the season and the list', async () => {
    const { wrapper, invalidated } = setup();
    const { result } = renderHook(() => useUpdateSeason(season), { wrapper });
    await act(() => result.current.mutateAsync({ name: 'X' }));
    expect(updateSeason).toHaveBeenCalledWith(7, { name: 'X' });
    expect(invalidated()).toEqual([
      seasonKeys.season(V, 7),
      seasonKeys.list(V, 3),
    ]);
  });

  it('useTransitionSeason adds matches and standings for start and cancel', async () => {
    const { wrapper, invalidated } = setup();
    const { result } = renderHook(() => useTransitionSeason(season), {
      wrapper,
    });
    await act(() => result.current.mutateAsync('registration_closed'));
    expect(transitionSeason).toHaveBeenCalledWith(7, {
      to: 'registration_closed',
    });
    expect(invalidated()).toEqual([
      seasonKeys.season(V, 7),
      seasonKeys.list(V, 3),
    ]);
    for (const to of ['regular_season', 'cancelled'] as const) {
      const run = setup();
      const hook = renderHook(() => useTransitionSeason(season), {
        wrapper: run.wrapper,
      });
      await act(() => hook.result.current.mutateAsync(to));
      expect(run.invalidated()).toEqual([
        seasonKeys.season(V, 7),
        seasonKeys.list(V, 3),
        seasonKeys.matchesAll(V, 7),
        seasonKeys.standings(V, 7),
      ]);
    }
  });

  it('useDecideTeam and useAssignDivision invalidate season, teams and list', async () => {
    const expected = [
      seasonKeys.season(V, 7),
      seasonKeys.teams(V, 7),
      seasonKeys.list(V, 3),
    ];
    const decide = setup();
    const d = renderHook(() => useDecideTeam(season), {
      wrapper: decide.wrapper,
    });
    const body = {
      status: 'approved' as const,
      reason: '',
      division_id: null,
      override_mmr_cap: true,
    };
    await act(() => d.result.current.mutateAsync({ teamId: 2, body }));
    expect(decideTeam).toHaveBeenCalledWith(7, 2, body);
    expect(decide.invalidated()).toEqual(expected);

    const assign = setup();
    const a = renderHook(() => useAssignDivision(season), {
      wrapper: assign.wrapper,
    });
    await act(() =>
      a.result.current.mutateAsync({ teamId: 2, divisionId: 11 }),
    );
    expect(assignTeamDivision).toHaveBeenCalledWith(7, 2, { division_id: 11 });
    expect(assign.invalidated()).toEqual(expected);
  });

  it('useDivisionMutations invalidate the season and its teams', async () => {
    const expected = [seasonKeys.season(V, 7), seasonKeys.teams(V, 7)];
    const run = setup();
    const { result } = renderHook(() => useDivisionMutations(season), {
      wrapper: run.wrapper,
    });
    await act(() =>
      result.current.create.mutateAsync({
        name: 'B',
        order: null,
        mmr_cap: null,
      }),
    );
    expect(run.invalidated()).toEqual(expected);
    await act(() =>
      result.current.update.mutateAsync({
        divisionId: 11,
        body: { name: 'C' },
      }),
    );
    expect(updateDivision).toHaveBeenCalledWith(7, 11, { name: 'C' });
    await act(() => result.current.remove.mutateAsync(11));
    expect(deleteDivision).toHaveBeenCalledWith(7, 11);
    expect(run.invalidated()).toEqual([...expected, ...expected, ...expected]);
  });

  it('formats a server error with its code', () => {
    const err = {
      response: { data: { detail: 'Teams pending.', code: 'teams_pending' } },
    };
    expect(seasonErrorMessage(err, 'fallback')).toBe(
      'Teams pending. (teams_pending)',
    );
    expect(seasonErrorMessage(new Error('x'), 'fallback')).toBe('fallback');
  });
});
