import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from '@tanstack/react-query';
import { discordKeys } from '~/components/discord/queryKeys';
import {
  usePermissionPreview,
  type PermissionQuery,
} from '~/features/discord-permissions/queries';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import {
  addCategory,
  getServerManagement,
  includeChannel,
  removeCategory,
  resetServerManagement,
  setDfRole,
  syncServerManagement,
  updateServerManagement,
} from './api';
import { invalidateManagementChecks, serverManagementKeys } from './queryKeys';
import {
  ACTIVE_SYNC_STATES,
  type AddCategoryRequest,
  type IncludeChannelRequest,
  type ServerManagementConfig,
  type ServerManagementPatch,
  type SetRoleRequest,
  type SyncQueued,
} from './schemas';

const log = getLogger('DiscordServerManagement');

export const CONFIG_STALE_MS = 30_000;
export const SYNC_POLL_MS = 5_000;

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
