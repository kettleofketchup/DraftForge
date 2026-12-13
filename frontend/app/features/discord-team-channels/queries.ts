import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from '@tanstack/react-query';
import { useRef } from 'react';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import {
  createTeamChannels,
  getDiscordJob,
  getTeamChannels,
  getTournamentChannelAccess,
  moveTeamPlayers,
  removeTeamChannels,
} from './api';
import { teamChannelKeys } from './queryKeys';
import {
  isTerminalJob,
  type CreateTeamChannelsRequest,
  type JobAccepted,
  type JobStatus,
  type TeamChannelScope,
  type TeamChannelsResponse,
} from './schemas';

const log = getLogger('DiscordTeamChannels');

export const CHANNELS_POLL_MS = 5_000;
export const JOB_FAST_POLL_MS = 1_500;
export const JOB_SLOW_POLL_MS = 5_000;
export const JOB_FAST_WINDOW_MS = 60_000;

function useViewerPk(): number | null {
  return useUserStore((state) => state.currentUser?.pk ?? null);
}

/**
 * Whether the server says this viewer manages channels for the scope. Events pass
 * `can_manage_discord_channels` from their payload; tournaments read the viewer endpoint.
 * Pending until both the current user and the tournament are known.
 */
export function useChannelAccess(
  scope: TeamChannelScope,
  eventFlag?: boolean,
): { allowed: boolean; pending: boolean } {
  const viewerPk = useViewerPk();
  const userResolved = useUserStore(
    (state) => state.currentUserStatus === 'resolved',
  );
  const tournament = scope.kind === 'tournament' && eventFlag === undefined;
  const { data, isPending } = useQuery({
    queryKey: teamChannelKeys.access(scope, viewerPk ?? 0),
    queryFn: () => getTournamentChannelAccess(scope.id),
    enabled: tournament && !!scope.id && viewerPk != null,
  });
  if (viewerPk == null) return { allowed: false, pending: !userResolved };
  if (!tournament) return { allowed: eventFlag === true, pending: false };
  return {
    allowed: data?.can_manage_discord_channels === true,
    pending: isPending,
  };
}

export function useTeamChannels(
  scope: TeamChannelScope,
  enabled = true,
): UseQueryResult<TeamChannelsResponse> {
  const viewerPk = useViewerPk();
  return useQuery({
    queryKey: teamChannelKeys.channels(scope, viewerPk ?? 0),
    queryFn: () => getTeamChannels(scope),
    enabled: enabled && !!scope.id && viewerPk != null,
    refetchInterval: (query) =>
      query.state.data?.job && !isTerminalJob(query.state.data.job)
        ? CHANNELS_POLL_MS
        : false,
  });
}

export type TeamChannelActionVars =
  | { action: 'create'; body: CreateTeamChannelsRequest }
  | { action: 'remove' }
  | { action: 'move_to_teams' }
  | { action: 'move_to_lobby' };

export function useTeamChannelAction(
  scope: TeamChannelScope,
): UseMutationResult<JobAccepted, Error, TeamChannelActionVars> {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars) => {
      switch (vars.action) {
        case 'create':
          return createTeamChannels(scope, vars.body);
        case 'remove':
          return removeTeamChannels(scope);
        case 'move_to_teams':
          return moveTeamPlayers(scope, 'to_teams');
        case 'move_to_lobby':
          return moveTeamPlayers(scope, 'to_lobby');
      }
    },
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: teamChannelKeys.scope(scope) }),
    onError: (error, vars) =>
      log.warn('dsm_team_channel_action_failed', {
        scope: scope.kind,
        id: scope.id,
        action: vars.action,
        error,
      }),
  });
}

export function useDiscordJob(jobId: string | null): UseQueryResult<JobStatus> {
  const viewerPk = useViewerPk();
  const started = useRef<{ jobId: string | null; at: number }>({
    jobId: null,
    at: 0,
  });
  if (started.current.jobId !== jobId)
    started.current = { jobId, at: Date.now() };
  return useQuery({
    queryKey: teamChannelKeys.job(jobId ?? '', viewerPk ?? 0),
    queryFn: () => getDiscordJob(jobId!),
    enabled: !!jobId && viewerPk != null,
    refetchInterval: (query) => {
      if (query.state.error || isTerminalJob(query.state.data)) return false;
      return Date.now() - started.current.at < JOB_FAST_WINDOW_MS
        ? JOB_FAST_POLL_MS
        : JOB_SLOW_POLL_MS;
    },
  });
}
