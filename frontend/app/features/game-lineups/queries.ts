import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseQueryResult,
} from '@tanstack/react-query';
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';
import {
  correctGameLineup,
  lockGameLineup,
  type LineupWriteResponse,
} from '~/components/api/gameAPI';
import type { BracketMatch } from '~/components/bracket/types';
import { useUserStore } from '~/store/userStore';
import { getLineupHistory, getLineupRevision } from './api';
import type {
  CorrectLineupBody,
  LineupHistoryPage,
  LineupRevisionDetail,
} from './schemas';
import {
  LINEUP_REVISION_PARAM,
  lineupRevisionTarget,
  resolveLineupView,
  type LineupView,
} from './selection';

export const gameLineupKeys = {
  game: (gameId: number | null | undefined) => ['game-lineup', gameId] as const,
  history: (
    gameId: number | null | undefined,
    cursor: string | null,
    viewerPk: number | null = null,
  ) => ['game-lineup', gameId, 'history', viewerPk, cursor] as const,
  revision: (
    gameId: number | null | undefined,
    revisionId: string | null,
    viewerPk: number | null = null,
  ) => ['game-lineup', gameId, 'revision', viewerPk, revisionId] as const,
};

function useViewerPk(): number | null {
  return useUserStore((state) => state.currentUser?.pk ?? null);
}

export function useGameLineupHistory(
  gameId: number,
  cursor: string | null,
  enabled = true,
  fresh = false,
): UseQueryResult<LineupHistoryPage | null> {
  const viewerPk = useViewerPk();
  return useQuery({
    queryKey: gameLineupKeys.history(gameId, cursor, viewerPk),
    queryFn: () => getLineupHistory(gameId, cursor),
    enabled,
    ...(fresh && { staleTime: 0, refetchOnMount: 'always' as const }),
  });
}

/** Revision content is immutable; the active pointer and people refresh on the default schedule. */
export function useGameLineupRevision(
  gameId: number | null | undefined,
  revisionId: string | null,
): UseQueryResult<LineupRevisionDetail | null> {
  const viewerPk = useViewerPk();
  return useQuery({
    queryKey: gameLineupKeys.revision(gameId, revisionId, viewerPk),
    queryFn: () => getLineupRevision(gameId!, revisionId!),
    enabled: gameId != null && revisionId != null,
  });
}

/** What a game view shows: live teams, a pinned pair, or an explicit gap. */
export function useLineupView(
  match: Pick<BracketMatch, 'gameId' | 'lineup' | 'liveTeamIds'> | null,
  selectedRevisionId: string | null,
): LineupView {
  const target = lineupRevisionTarget(match?.lineup, selectedRevisionId);
  const query = useGameLineupRevision(match?.gameId, target);
  return resolveLineupView({
    gameId: match?.gameId,
    summary: match?.lineup,
    selectedRevisionId,
    winningTeamId: match?.liveTeamIds?.winning,
    detail: query.data,
    isLoading: query.isPending && target != null,
    isError: query.isError,
  });
}

/**
 * The explicitly selected lineup revision: the `lineup_revision` URL
 * parameter, or local state in the embedded bracket. Null means the active lineup.
 */
export function useLineupRevisionSelection(
  embedded: boolean,
  gameId: number | null | undefined,
): { selectedRevisionId: string | null; select: (id: string | null) => void } {
  const [searchParams, setSearchParams] = useSearchParams();
  const [local, setLocal] = useState<{
    gameId: number | null | undefined;
    id: string | null;
  }>({ gameId, id: null });

  useEffect(() => {
    setLocal((current) =>
      current.gameId === gameId ? current : { gameId, id: null },
    );
  }, [gameId]);

  const select = useCallback(
    (id: string | null) => {
      if (embedded) {
        setLocal({ gameId, id });
        return;
      }
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          if (id) next.set(LINEUP_REVISION_PARAM, id);
          else next.delete(LINEUP_REVISION_PARAM);
          return next;
        },
        { replace: true },
      );
    },
    [embedded, gameId, setSearchParams],
  );

  const selectedRevisionId = embedded
    ? local.gameId === gameId
      ? local.id
      : null
    : searchParams.get(LINEUP_REVISION_PARAM);
  return { selectedRevisionId, select };
}

export function invalidateLineup(
  client: QueryClient,
  gameId: number,
  tournamentId: number | null | undefined,
): void {
  if (tournamentId != null) {
    client.invalidateQueries({ queryKey: ['bracket', tournamentId] });
  }
  client.invalidateQueries({ queryKey: gameLineupKeys.game(gameId) });
}

export function useLockLineup(
  gameId: number,
  tournamentId: number | null | undefined,
) {
  const client = useQueryClient();
  return useMutation<LineupWriteResponse, unknown, number>({
    mutationKey: ['game-lineup-lock', gameId],
    mutationFn: (expectedVersion) => lockGameLineup(gameId, expectedVersion),
    onSettled: () => invalidateLineup(client, gameId, tournamentId),
  });
}

export function useCorrectLineup(
  gameId: number,
  tournamentId: number | null | undefined,
) {
  const client = useQueryClient();
  return useMutation<LineupWriteResponse, unknown, CorrectLineupBody>({
    mutationKey: ['game-lineup-correct', gameId],
    mutationFn: (body) => correctGameLineup(gameId, body),
    onSettled: () => invalidateLineup(client, gameId, tournamentId),
  });
}
