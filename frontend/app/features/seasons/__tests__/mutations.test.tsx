// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { leagueKeys } from '~/components/league/hooks/leagueKeys';
import { useUserStore } from '~/store/userStore';
import {
  addTeamMember,
  assignTeamDivision,
  cancelMatch,
  changeMemberRole,
  confirmMatch,
  createDivision,
  createSeason,
  createSeasonTemplate,
  decideTeam,
  deleteDivision,
  deleteSeasonTemplate,
  enterResult,
  generateRound,
  proposeReschedule,
  registerTeam,
  rejectReport,
  removeTeamMember,
  renameTeam,
  reportMatch,
  respondReport,
  respondReschedule,
  saveSeasonAsTemplate,
  setMatchTime,
  transitionSeason,
  updateDivision,
  updateSeason,
  updateSeasonNotifications,
  updateSeasonSettings,
  updateSeasonTemplate,
  withdrawReschedule,
  withdrawTeam,
} from '../api';
import {
  seasonErrorMessage,
  useAddMember,
  useAssignDivision,
  useCancelMatch,
  useChangeRole,
  useConfirmMatch,
  useCreateSeason,
  useDecideTeam,
  useDivisionMutations,
  useEnterResult,
  useGenerateRound,
  useProposeReschedule,
  useRegisterTeam,
  useRejectReport,
  useRemoveMember,
  useRenameTeam,
  useReportMatch,
  useRespondReport,
  useRespondReschedule,
  useSaveAsTemplate,
  useSetMatchTime,
  useTemplateMutations,
  useTransitionSeason,
  useUpdateSeason,
  useUpdateSeasonNotifications,
  useUpdateSeasonSettings,
  useWithdrawReschedule,
  useWithdrawTeam,
} from '../mutations';
import { seasonKeys } from '../queryKeys';
import { seasonConfigFromTemplate, toTemplateWrite } from '../schemas';
import {
  notificationConfig,
  seasonDetail,
  seasonMatch,
  seasonTeam,
  seasonTemplate,
} from './fixtures';

vi.mock('../api', () => ({
  createSeason: vi.fn(),
  updateSeason: vi.fn(),
  transitionSeason: vi.fn(),
  decideTeam: vi.fn(),
  assignTeamDivision: vi.fn(),
  createDivision: vi.fn(),
  updateDivision: vi.fn(),
  deleteDivision: vi.fn(),
  registerTeam: vi.fn(),
  addTeamMember: vi.fn(),
  removeTeamMember: vi.fn(),
  changeMemberRole: vi.fn(),
  renameTeam: vi.fn(),
  withdrawTeam: vi.fn(),
  reportMatch: vi.fn(),
  respondReport: vi.fn(),
  confirmMatch: vi.fn(),
  rejectReport: vi.fn(),
  enterResult: vi.fn(),
  cancelMatch: vi.fn(),
  setMatchTime: vi.fn(),
  proposeReschedule: vi.fn(),
  respondReschedule: vi.fn(),
  withdrawReschedule: vi.fn(),
  generateRound: vi.fn(),
  updateSeasonSettings: vi.fn(),
  createSeasonTemplate: vi.fn(),
  updateSeasonTemplate: vi.fn(),
  updateSeasonNotifications: vi.fn(),
  deleteSeasonTemplate: vi.fn(),
  saveSeasonAsTemplate: vi.fn(),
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
  vi.mocked(registerTeam).mockResolvedValue(seasonTeam(1));
  vi.mocked(addTeamMember).mockResolvedValue(seasonTeam(1));
  vi.mocked(removeTeamMember).mockResolvedValue();
  vi.mocked(changeMemberRole).mockResolvedValue(seasonTeam(1));
  vi.mocked(renameTeam).mockResolvedValue(seasonTeam(1));
  vi.mocked(withdrawTeam).mockResolvedValue(seasonTeam(1));
  for (const fn of [
    reportMatch,
    respondReport,
    confirmMatch,
    rejectReport,
    enterResult,
    cancelMatch,
    setMatchTime,
  ])
    vi.mocked(fn).mockResolvedValue(seasonMatch(40));
  const proposal = {
    pk: 9,
    match_id: 40,
    proposed_at: '2026-12-08T01:30:00Z',
    proposed_by_team_id: 1,
    status: 'pending' as const,
    created_at: '2026-12-01T00:00:00Z',
    responded_at: null,
  };
  vi.mocked(proposeReschedule).mockResolvedValue(proposal);
  vi.mocked(respondReschedule).mockResolvedValue(proposal);
  vi.mocked(withdrawReschedule).mockResolvedValue(proposal);
  vi.mocked(generateRound).mockResolvedValue([]);
  vi.mocked(updateSeasonSettings).mockResolvedValue({ enabled: true });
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
        team_mmr_total_cap: null,
        player_mmr_cap: null,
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

  it('seasonErrorMessage keeps non-cap errors', () => {
    const err = {
      response: { data: { detail: 'Roster is full.', code: 'roster_full' } },
    };
    expect(seasonErrorMessage(err, 'fallback')).toBe(
      'Roster is full. (roster_full)',
    );
  });

  it('falls back to the detail for a malformed mmr_cap', () => {
    const err = {
      response: {
        data: {
          detail: 'Over the cap.',
          code: 'mmr_cap_exceeded',
          mmr_cap: { cap_kind: 'x' },
        },
      },
    };
    expect(seasonErrorMessage(err, 'fallback')).toBe(
      'Over the cap. (mmr_cap_exceeded)',
    );
  });

  it('formats a valid mmr_cap payload as the cap message', () => {
    const err = {
      response: {
        data: {
          detail: 'Over the cap.',
          code: 'mmr_cap_exceeded',
          mmr_cap: {
            cap_kind: 'team_total',
            limit: 25000,
            actual: 25400,
            member_user_id: null,
          },
        },
      },
    };
    expect(seasonErrorMessage(err, 'fallback')).toBe(
      'Team MMR would be 25400, over the cap of 25000 by 400.',
    );
  });
});

describe('season captain mutations', () => {
  it('useRegisterTeam invalidates season, teams and list', async () => {
    const run = setup();
    const { result } = renderHook(() => useRegisterTeam(season), {
      wrapper: run.wrapper,
    });
    const body = {
      name: 'T',
      members: [
        { user_id: 2, discord_username: null, role: 'player' as const },
      ],
    };
    await act(() => result.current.mutateAsync(body));
    expect(registerTeam).toHaveBeenCalledWith(7, body);
    expect(run.invalidated()).toEqual([
      seasonKeys.season(V, 7),
      seasonKeys.teams(V, 7),
      seasonKeys.list(V, 3),
    ]);
  });

  it('useChangeRole sends override_mmr_cap false', async () => {
    const run = setup();
    const { result } = renderHook(() => useChangeRole(season), {
      wrapper: run.wrapper,
    });
    await act(() =>
      result.current.mutateAsync({ teamId: 4, userId: 2, role: 'player' }),
    );
    expect(vi.mocked(changeMemberRole).mock.calls[0][3]).toEqual({
      role: 'player',
      override_mmr_cap: false,
    });
  });

  it('roster edits invalidate the season and its teams', async () => {
    const expected = [seasonKeys.season(V, 7), seasonKeys.teams(V, 7)];
    const run = setup();
    const { result } = renderHook(
      () => ({
        add: useAddMember(season),
        remove: useRemoveMember(season),
        role: useChangeRole(season),
        rename: useRenameTeam(season),
      }),
      { wrapper: run.wrapper },
    );
    const addBody = {
      user_id: 2,
      discord_username: null,
      role: 'substitute' as const,
      override_mmr_cap: false,
    };
    await act(() =>
      result.current.add.mutateAsync({ teamId: 4, body: addBody }),
    );
    expect(addTeamMember).toHaveBeenCalledWith(7, 4, addBody);
    await act(() =>
      result.current.remove.mutateAsync({ teamId: 4, userId: 2 }),
    );
    expect(removeTeamMember).toHaveBeenCalledWith(7, 4, 2);
    await act(() =>
      result.current.role.mutateAsync({ teamId: 4, userId: 2, role: 'player' }),
    );
    expect(changeMemberRole).toHaveBeenCalledWith(7, 4, 2, {
      role: 'player',
      override_mmr_cap: false,
    });
    const renameBody = { name: 'New', captain_user_id: null };
    await act(() =>
      result.current.rename.mutateAsync({ teamId: 4, body: renameBody }),
    );
    expect(renameTeam).toHaveBeenCalledWith(7, 4, renameBody);
    expect(run.invalidated()).toEqual([
      ...expected,
      ...expected,
      ...expected,
      ...expected,
    ]);
  });

  it('useWithdrawTeam also invalidates matches and standings', async () => {
    const run = setup();
    const { result } = renderHook(() => useWithdrawTeam(season), {
      wrapper: run.wrapper,
    });
    await act(() => result.current.mutateAsync(4));
    expect(withdrawTeam).toHaveBeenCalledWith(7, 4);
    expect(run.invalidated()).toEqual([
      seasonKeys.season(V, 7),
      seasonKeys.teams(V, 7),
      seasonKeys.list(V, 3),
      seasonKeys.matchesAll(V, 7),
      seasonKeys.standings(V, 7),
    ]);
  });
});

describe('season match mutations', () => {
  const regular = { pk: 40, stage: 'regular' as const };
  const playoff = { pk: 41, stage: 'playoff' as const };
  const resultKeys = [
    seasonKeys.season(V, 7),
    seasonKeys.matchesAll(V, 7),
    seasonKeys.standings(V, 7),
  ];

  it('result writes invalidate season, matches and standings', async () => {
    const run = setup();
    const { result } = renderHook(
      () => ({
        report: useReportMatch(season),
        respond: useRespondReport(season),
        confirm: useConfirmMatch(season),
        reject: useRejectReport(season),
        enter: useEnterResult(season),
        cancel: useCancelMatch(season),
      }),
      { wrapper: run.wrapper },
    );
    const games = [{ winner_team_id: 1, steam_match_id: null }];
    await act(() =>
      result.current.report.mutateAsync({ match: regular, games }),
    );
    expect(reportMatch).toHaveBeenCalledWith(7, 40, { games });
    await act(() =>
      result.current.respond.mutateAsync({
        match: regular,
        agree: false,
        reason: 'No',
      }),
    );
    expect(respondReport).toHaveBeenCalledWith(7, 40, {
      agree: false,
      reason: 'No',
    });
    await act(() => result.current.confirm.mutateAsync({ match: regular }));
    expect(confirmMatch).toHaveBeenCalledWith(7, 40);
    await act(() => result.current.reject.mutateAsync({ match: regular }));
    expect(rejectReport).toHaveBeenCalledWith(7, 40);
    const body = { forfeit_by: 1, double_forfeit: false };
    await act(() => result.current.enter.mutateAsync({ match: regular, body }));
    expect(enterResult).toHaveBeenCalledWith(7, 40, body);
    await act(() =>
      result.current.cancel.mutateAsync({ match: regular, reason: 'Outage' }),
    );
    expect(cancelMatch).toHaveBeenCalledWith(7, 40, { reason: 'Outage' });
    expect(run.invalidated()).toEqual(
      Array.from({ length: 6 }, () => resultKeys).flat(),
    );
  });

  it('playoff results also invalidate the list for the champion', async () => {
    const run = setup();
    const { result } = renderHook(() => useConfirmMatch(season), {
      wrapper: run.wrapper,
    });
    await act(() => result.current.mutateAsync({ match: playoff }));
    expect(run.invalidated()).toEqual([...resultKeys, seasonKeys.list(V, 3)]);
  });

  it('reschedules and set time invalidate the matches', async () => {
    const run = setup();
    const { result } = renderHook(
      () => ({
        propose: useProposeReschedule(season),
        respond: useRespondReschedule(season),
        withdraw: useWithdrawReschedule(season),
        time: useSetMatchTime(season),
      }),
      { wrapper: run.wrapper },
    );
    const at = '2026-12-08T01:30:00.000Z';
    await act(() =>
      result.current.propose.mutateAsync({ matchId: 40, proposedAt: at }),
    );
    expect(proposeReschedule).toHaveBeenCalledWith(7, 40, { proposed_at: at });
    await act(() =>
      result.current.respond.mutateAsync({
        matchId: 40,
        proposalId: 9,
        accept: true,
      }),
    );
    expect(respondReschedule).toHaveBeenCalledWith(7, 40, 9, { accept: true });
    await act(() =>
      result.current.withdraw.mutateAsync({ matchId: 40, proposalId: 9 }),
    );
    expect(withdrawReschedule).toHaveBeenCalledWith(7, 40, 9);
    await act(() =>
      result.current.time.mutateAsync({ matchId: 40, scheduledAt: at }),
    );
    expect(setMatchTime).toHaveBeenCalledWith(7, 40, { scheduled_at: at });
    expect(run.invalidated()).toEqual(
      Array.from({ length: 4 }, () => seasonKeys.matchesAll(V, 7)),
    );
  });

  it('useGenerateRound invalidates the season and matches', async () => {
    const run = setup();
    const { result } = renderHook(() => useGenerateRound(season), {
      wrapper: run.wrapper,
    });
    await act(() => result.current.mutateAsync(3));
    expect(generateRound).toHaveBeenCalledWith(7, { round: 3 });
    expect(run.invalidated()).toEqual([
      seasonKeys.season(V, 7),
      seasonKeys.matchesAll(V, 7),
    ]);
  });

  it('useUpdateSeasonSettings invalidates the league and its seasons list', async () => {
    const run = setup();
    const { result } = renderHook(() => useUpdateSeasonSettings(3), {
      wrapper: run.wrapper,
    });
    await act(() => result.current.mutateAsync(true));
    expect(updateSeasonSettings).toHaveBeenCalledWith(3, { enabled: true });
    expect(run.invalidated()).toEqual([
      seasonKeys.settings(V, 3),
      leagueKeys.all,
      seasonKeys.list(V, 3),
    ]);
  });
});

describe('useUpdateSeasonNotifications', () => {
  it('saves the config and refreshes only the notifications', async () => {
    const config = notificationConfig({ enabled: false });
    vi.mocked(updateSeasonNotifications).mockResolvedValue(config);
    const run = setup();
    const { result } = renderHook(() => useUpdateSeasonNotifications(7), {
      wrapper: run.wrapper,
    });
    await act(() => result.current.mutateAsync(config));
    expect(updateSeasonNotifications).toHaveBeenCalledWith(7, config);
    expect(run.invalidated()).toEqual([seasonKeys.notifications(V, 7)]);
  });
});

describe('season template mutations', () => {
  it('every template write refreshes the league templates', async () => {
    const template = seasonTemplate(4);
    vi.mocked(createSeasonTemplate).mockResolvedValue(template);
    vi.mocked(updateSeasonTemplate).mockResolvedValue(template);
    vi.mocked(deleteSeasonTemplate).mockResolvedValue();
    vi.mocked(saveSeasonAsTemplate).mockResolvedValue(template);
    const run = setup();
    const { result } = renderHook(
      () => ({ t: useTemplateMutations(3), save: useSaveAsTemplate(season) }),
      { wrapper: run.wrapper },
    );
    const body = toTemplateWrite(
      {
        ...seasonConfigFromTemplate(template),
        name: 'Main',
        description: '',
        is_default: false,
      },
      undefined,
      null,
    );
    const saveBody = {
      name: 'Main',
      description: '',
      is_default: false,
      notifications_enabled: true,
    };
    await act(() => result.current.t.create.mutateAsync(body));
    expect(createSeasonTemplate).toHaveBeenCalledWith(3, body);
    await act(() =>
      result.current.t.update.mutateAsync({ templateId: 4, body }),
    );
    expect(updateSeasonTemplate).toHaveBeenCalledWith(3, 4, body);
    await act(() => result.current.t.remove.mutateAsync(4));
    expect(deleteSeasonTemplate).toHaveBeenCalledWith(3, 4);
    await act(() => result.current.save.mutateAsync(saveBody));
    expect(saveSeasonAsTemplate).toHaveBeenCalledWith(7, saveBody);
    expect(run.invalidated()).toEqual(
      Array.from({ length: 4 }, () => seasonKeys.templates(V, 3)),
    );
  });
});
