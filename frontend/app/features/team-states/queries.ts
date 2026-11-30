import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { getTeamState } from './api';
import type { TeamState } from './schemas';

export const teamStateKeys = {
  all: ['team-state'] as const,
  detail: (stateId: string | null) => ['team-state', stateId] as const,
};

/** Recorded states never change; people hydration refetches on the default schedule. */
export function useTeamState(
  stateId: string | null,
): UseQueryResult<TeamState | null> {
  return useQuery({
    queryKey: teamStateKeys.detail(stateId),
    queryFn: () => getTeamState(stateId!),
    enabled: stateId != null,
  });
}
