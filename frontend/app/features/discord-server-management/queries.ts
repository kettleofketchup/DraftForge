import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from '@tanstack/react-query';
import { useRef } from 'react';
import { discordKeys } from '~/components/discord/queryKeys';
import {
  usePermissionPreview,
  type PermissionQuery,
} from '~/features/discord-permissions/queries';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import {
  addCategory,
  createTeamChannels,
  getDiscordJob,
  getServerManagement,
  getTeamChannels,
  getTournamentChannelContext,
  includeChannel,
  moveTeamMembers,
  removeCategory,
  removeTeamChannels,
  resetServerManagement,
  setDfRole,
  syncServerManagement,
  updateCategory,
  updateServerManagement,
} from './api';
import { invalidateManagementChecks, serverManagementKeys } from './queryKeys';
import {
  ACTIVE_SYNC_STATES,
  TERMINAL_JOB_STATES,
  type AddCategoryRequest,
  type CreateTeamChannelsRequest,
  type IncludeChannelRequest,
  type JobAccepted,
  type JobStatus,
  type ServerManagementConfig,
  type ServerManagementPatch,
  type SetRoleRequest,
  type SyncQueued,
  type TeamChannelScope,
  type TeamChannelsResponse,
  type UpdateCategoryRequest,
} from './schemas';

const log = getLogger('DiscordServerManagement');

export const CONFIG_STALE_MS = 30_000;
export const SYNC_POLL_MS = 5_000;
export const JOB_FAST_POLL_MS = 1_500;
export const JOB_SLOW_POLL_MS = 5_000;
export const JOB_FAST_WINDOW_MS = 60_000;

function useViewerPk(): number | null {
  return useUserStore((state) => state.currentUser?.pk ?? null);
}

export function useServerManagement(
  orgId: number,
  enabled: boolean,
): UseQueryResult<ServerManagementConfig> {
  const viewerPk = useViewerPk();
  return useQuery({
    queryKey: serverManagementKeys.config(orgId, viewerPk ?? 0),
    queryFn: () => getServerManagement(orgId),
    enabled: enabled && !!orgId && viewerPk != null,
    staleTime: CONFIG_STALE_MS,
    refetchInterval: (query) =>
      query.state.data &&
      ACTIVE_SYNC_STATES.includes(query.state.data.sync.state)
        ? SYNC_POLL_MS
        : false,
  });
}

async function invalidateConfig(
  qc: QueryClient,
  orgId: number,
  discordLists: boolean,
): Promise<void> {
  const pending: Promise<void>[] = [
    qc.invalidateQueries({ queryKey: serverManagementKeys.configs(orgId) }),
    invalidateManagementChecks(qc, orgId),
  ];
  if (discordLists) {
    pending.push(
      qc.invalidateQueries({ queryKey: discordKeys.roles(orgId) }),
      qc.invalidateQueries({ queryKey: discordKeys.channels(orgId) }),
    );
  }
  await Promise.all(pending);
}

function useConfigMutation<TVars, TData>(
  orgId: number,
  name: string,
  mutationFn: (vars: TVars) => Promise<TData>,
  discordLists = false,
): UseMutationResult<TData, Error, TVars> {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => invalidateConfig(qc, orgId, discordLists),
    onError: (error) =>
      log.warn('dsm_mutation_failed', { orgId, mutation: name, error }),
  });
}

export function useUpdateServerManagement(
  orgId: number,
): UseMutationResult<
  ServerManagementConfig,
  Error,
  Partial<ServerManagementPatch>
> {
  return useConfigMutation(orgId, 'update', (patch) =>
    updateServerManagement(orgId, patch),
  );
}

export function useSetDfRole(
  orgId: number,
): UseMutationResult<ServerManagementConfig, Error, SetRoleRequest> {
  return useConfigMutation(
    orgId,
    'set_role',
    (body) => setDfRole(orgId, body),
    true,
  );
}

export function useAddCategory(
  orgId: number,
): UseMutationResult<ServerManagementConfig, Error, AddCategoryRequest> {
  return useConfigMutation(
    orgId,
    'add_category',
    (body) => addCategory(orgId, body),
    true,
  );
}

export function useUpdateCategory(
  orgId: number,
): UseMutationResult<
  ServerManagementConfig,
  Error,
  { categoryPk: number; body: UpdateCategoryRequest }
> {
  return useConfigMutation(
    orgId,
    'update_category',
    ({ categoryPk, body }) => updateCategory(orgId, categoryPk, body),
    true,
  );
}

export function useRemoveCategory(
  orgId: number,
): UseMutationResult<
  ServerManagementConfig,
  Error,
  { categoryPk: number; deleteChannel?: boolean }
> {
  return useConfigMutation(
    orgId,
    'remove_category',
    ({ categoryPk, deleteChannel }) =>
      removeCategory(orgId, categoryPk, deleteChannel),
    true,
  );
}

export function useIncludeChannel(
  orgId: number,
): UseMutationResult<
  ServerManagementConfig,
  Error,
  { categoryPk: number; body: IncludeChannelRequest }
> {
  return useConfigMutation(
    orgId,
    'include_channel',
    ({ categoryPk, body }) => includeChannel(orgId, categoryPk, body),
    true,
  );
}

export function useSyncNow(
  orgId: number,
): UseMutationResult<SyncQueued, Error, void> {
  return useConfigMutation(orgId, 'sync', () => syncServerManagement(orgId));
}

export function useResetServerManagement(
  orgId: number,
): UseMutationResult<ServerManagementConfig, Error, void> {
  return useConfigMutation(
    orgId,
    'reset',
    () => resetServerManagement(orgId),
    true,
  );
}

export function useManagementChecks(
  orgId: number,
  guildId: string | null = null,
  enabled = true,
): PermissionQuery {
  return usePermissionPreview({
    scope: { kind: 'org-management', orgId, guildId },
    descriptors: [],
    enabled,
  });
}

function jobActive(job: JobStatus | null | undefined): boolean {
  return (
    !!job && !(TERMINAL_JOB_STATES as readonly string[]).includes(job.state)
  );
}

export function useTeamChannels(
  scope: TeamChannelScope,
  enabled = true,
): UseQueryResult<TeamChannelsResponse> {
  const viewerPk = useViewerPk();
  return useQuery({
    queryKey: serverManagementKeys.teamChannels(
      scope.kind,
      scope.id,
      viewerPk ?? 0,
    ),
    queryFn: () => getTeamChannels(scope),
    enabled: enabled && !!scope.id && viewerPk != null,
    refetchInterval: (query) =>
      jobActive(query.state.data?.job) ? SYNC_POLL_MS : false,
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
          return moveTeamMembers(scope, { direction: 'to_teams' });
        case 'move_to_lobby':
          return moveTeamMembers(scope, { direction: 'to_lobby' });
      }
    },
    onSuccess: () =>
      qc.invalidateQueries({
        queryKey: serverManagementKeys.teamChannelsScope(scope.kind, scope.id),
      }),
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
  const started = useRef<{ jobId: string | null; at: number }>({
    jobId: null,
    at: 0,
  });
  if (started.current.jobId !== jobId)
    started.current = { jobId, at: Date.now() };
  return useQuery({
    queryKey: serverManagementKeys.job(jobId ?? ''),
    queryFn: () => getDiscordJob(jobId!),
    enabled: !!jobId,
    refetchInterval: (query) => {
      if (query.state.data && !jobActive(query.state.data)) return false;
      return Date.now() - started.current.at < JOB_FAST_WINDOW_MS
        ? JOB_FAST_POLL_MS
        : JOB_SLOW_POLL_MS;
    },
  });
}

export function useTournamentChannelContext(tournamentId: number | null) {
  return useQuery({
    queryKey: serverManagementKeys.tournamentContext(tournamentId ?? -1),
    queryFn: () => getTournamentChannelContext(tournamentId!),
    enabled: tournamentId != null,
  });
}
