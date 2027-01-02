// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { getTournamentViewer } from '~/features/tournament-viewer/api';
import { useActivityViewStore } from '~/store/activityViewStore';
import { useUserStore } from '~/store/userStore';
import { TestQueryClientProvider as wrapper } from '~/test/TestQueryClientProvider';
import {
  useCanManageCurrentTournament,
  useCanManageTournament,
} from './useCanManageTournament';

vi.mock('~/features/tournament-viewer/api', () => ({
  getTournamentViewer: vi.fn(),
}));

const LEAGUE_PK = 9;
const ORG_PK = 8;
const tournament = { league_pk: LEAGUE_PK, organization_pk: ORG_PK };

function asUser(fields: Partial<UserType> | null) {
  useUserStore.setState({
    currentUser: fields
      ? ({ pk: 1, username: 'u', ...fields } as UserType)
      : null,
  } as never);
}

function can(t = tournament as Parameters<typeof useCanManageTournament>[0]) {
  return renderHook(() => useCanManageTournament(t), { wrapper }).result
    .current;
}

afterEach(() =>
  useUserStore.setState({ currentUser: null, tournament: null } as never),
);

describe('useCanManageTournament', () => {
  it.each([
    ['site staff', { is_staff: true }],
    ['superuser', { is_superuser: true }],
    ['org admin/owner', { admin_organization_ids: [ORG_PK] }],
    ['org staff', { staff_organization_ids: [ORG_PK] }],
    ['league admin', { admin_league_ids: [LEAGUE_PK] }],
    ['league staff', { staff_league_ids: [LEAGUE_PK] }],
  ])('grants %s', (_label, fields) => {
    asUser(fields as Partial<UserType>);
    expect(can()).toBe(true);
  });

  it.each([
    ['a plain user', {}],
    ['staff of another org', { staff_organization_ids: [99] }],
    ['staff of another league', { staff_league_ids: [99] }],
  ])('denies %s', (_label, fields) => {
    asUser(fields as Partial<UserType>);
    expect(can()).toBe(false);
  });

  it('denies anonymous viewers', () => {
    asUser(null);
    expect(can()).toBe(false);
  });

  it('grants event-org staff on a league-less tournament', () => {
    asUser({ staff_organization_ids: [ORG_PK] });
    expect(can({ league_pk: null, organization_pk: ORG_PK })).toBe(true);
  });

  it('denies league staff on a league-less tournament', () => {
    asUser({ staff_league_ids: [LEAGUE_PK] });
    expect(can({ league_pk: null, organization_pk: ORG_PK })).toBe(false);
  });

  it('applies a server grant only to the matching tournament and viewer', async () => {
    const viewer = vi.mocked(getTournamentViewer);
    viewer.mockResolvedValue({ can_edit_tournament: false });
    viewer.mockResolvedValueOnce({ can_edit_tournament: true });
    asUser({});
    const { result, rerender } = renderHook(
      (pk: number) => useCanManageTournament({ ...tournament, pk }),
      { wrapper, initialProps: 55 },
    );
    expect(result.current).toBe(false);
    await waitFor(() => expect(result.current).toBe(true));
    expect(viewer).toHaveBeenCalledWith(55);
    rerender(56);
    expect(result.current).toBe(false);
    expect(viewer).toHaveBeenCalledWith(56);
    act(() => asUser({ pk: 2 }));
    rerender(55);
    expect(result.current).toBe(false);
  });

  it('uses the Discord Activity viewer grant only for its tournament', () => {
    asUser({});
    vi.mocked(getTournamentViewer).mockClear();
    window.history.replaceState(null, '', '/activity');
    try {
      useActivityViewStore.setState({
        drafts: {
          tournament: { id: 55, name: 'Cup', can_edit_tournament: true },
        },
      } as never);
      expect(can({ pk: 55 })).toBe(true);
      expect(can({ pk: 56 })).toBe(false);
      expect(getTournamentViewer).not.toHaveBeenCalled();
    } finally {
      window.history.replaceState(null, '', '/');
      act(() => useActivityViewStore.getState().reset());
    }
  });

  it('reads the store tournament', () => {
    asUser({ staff_league_ids: [LEAGUE_PK] });
    useUserStore.setState({ tournament } as never);
    expect(
      renderHook(() => useCanManageCurrentTournament(), { wrapper }).result
        .current,
    ).toBe(true);
  });
});
