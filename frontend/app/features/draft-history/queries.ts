import {
  useQuery,
  type QueryClient,
  type UseQueryResult,
} from '@tanstack/react-query';
import { getDraftCheckpoint, getDraftHistory } from './api';
import type {
  CachedCheckpointDetail,
  DraftHistoryPage,
  PageCheckpoint,
} from './schemas';

export const draftHistoryKeys = {
  draft: (draftId: number | null) => ['draft-history', draftId] as const,
  page: (draftId: number | null, runId: string | null, cursor: number) =>
    ['draft-history', draftId, runId, cursor] as const,
  checkpoint: (draftId: number | null, checkpointId: string | null) =>
    ['draft-checkpoint', draftId, checkpointId] as const,
};

export function draftHistoryPageOptions(
  draftId: number,
  runId: string | null,
  cursor: number,
) {
  return {
    queryKey: draftHistoryKeys.page(draftId, runId, cursor),
    queryFn: () => getDraftHistory(draftId, runId, cursor),
  };
}

export function useDraftHistory(
  draftId: number | null,
  runId: string | null,
  cursor: number,
  enabled = true,
): UseQueryResult<DraftHistoryPage | null> {
  return useQuery({
    queryKey: draftHistoryKeys.page(draftId, runId, cursor),
    queryFn: () => getDraftHistory(draftId!, runId, cursor),
    enabled: enabled && draftId != null,
  });
}

/** Immutable checkpoint content; people hydration still refreshes on the default schedule. */
export function useDraftCheckpoint(
  draftId: number | null,
  checkpointId: string | null,
): UseQueryResult<CachedCheckpointDetail | null> {
  return useQuery<CachedCheckpointDetail | null>({
    queryKey: draftHistoryKeys.checkpoint(draftId, checkpointId),
    queryFn: () => getDraftCheckpoint(draftId!, checkpointId!),
    enabled: draftId != null && checkpointId != null,
  });
}

/** Seeds a checkpoint from a loaded page so its teams show at once; stale, so the detail still fetches the pool. */
export function seedCheckpointFromPage(
  client: QueryClient,
  draftId: number,
  page: DraftHistoryPage,
  checkpoint: PageCheckpoint,
): void {
  const key = draftHistoryKeys.checkpoint(draftId, checkpoint.id);
  if (client.getQueryData(key) !== undefined) return;
  const states: DraftHistoryPage['states'] = {};
  for (const stateId of Object.values(checkpoint.team_states)) {
    if (stateId && page.states[stateId]) states[stateId] = page.states[stateId];
  }
  client.setQueryData<CachedCheckpointDetail>(
    key,
    { checkpoint, states, people: page.people },
    { updatedAt: 0 },
  );
}
