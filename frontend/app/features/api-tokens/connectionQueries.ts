import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { toast } from 'sonner';
import { ZodError } from 'zod';
import { apiTokenKeys, type OrgFeatureAccess } from '~/features/org-features';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import {
  archiveConnection,
  createConnection,
  getConnection,
  getConnectionRun,
  getPromotionOutbox,
  getPromotionStream,
  issueConnectionKey,
  listConnectionDeliveries,
  listConnectionRuns,
  listConnections,
  pullConnection,
  requestDestinationConsent,
  resumeConnectionDeliveries,
  resumePromotionOutbox,
  resyncConnectionDeliveries,
  revokeConnectionKey,
  sendPromotionBacklog,
  setPromotionBinding,
  testConnection,
  updateConnection,
} from './connectionApi';
import { connectionKeys } from './connectionQueryKeys';
import type {
  ApiConnection,
  ConnectionCreate,
  ConnectionPatch,
  ConnectionRun,
  ConsentChallengeRequest,
  DeliveryPage,
  DeliveryState,
  IssueKeyOptions,
  IssuedKey,
  PromotionEventBinding,
  PromotionOutbox,
  PromotionStream,
  RunPage,
  RunState,
  TestDirection,
} from './connectionSchemas';
import {
  connectionErrorCode,
  connectionErrorMessage,
} from './connectionSchemas';

const log = getLogger('api-tokens/consent');
const CONSENT_POLL_MS = 5000;

export function canManageConnections(access: OrgFeatureAccess): boolean {
  return access.settled && access.canUseApiTokens;
}

export function useConnections(
  orgId: number,
  access: OrgFeatureAccess,
  enabled = true,
): UseQueryResult<ApiConnection[]> {
  return useQuery({
    queryKey: connectionKeys.list(orgId, access.viewerPk),
    queryFn: ({ signal }) => listConnections(orgId, signal),
    enabled: enabled && canManageConnections(access),
  });
}

export function useConnection(
  orgId: number,
  access: OrgFeatureAccess,
  connectionId: number | null,
  enabled = true,
): UseQueryResult<ApiConnection> {
  return useQuery({
    queryKey: connectionKeys.detail(orgId, access.viewerPk, connectionId ?? 0),
    queryFn: ({ signal }) => getConnection(orgId, connectionId ?? 0, signal),
    enabled: enabled && connectionId != null && canManageConnections(access),
    refetchInterval: (query) =>
      consentPollInterval(query.state.data, query.state.status === 'error'),
    refetchIntervalInBackground: false,
  });
}

function consentPollInterval(
  row: ApiConnection | undefined,
  failed: boolean,
): number | false {
  if (failed || !pageVisible() || !row) return false;
  const { challenge, capabilities } = row.destination_consent;
  if (
    !challenge ||
    !['queued', 'sending', 'delivered'].includes(challenge.state) ||
    !Object.values(capabilities).some(
      (capability) => capability.state === 'pending',
    )
  )
    return false;
  const expiresAt = Date.parse(challenge.expires_at ?? '');
  if (!Number.isFinite(expiresAt) || expiresAt <= Date.now()) return false;
  return expiresAt - Date.now() <= CONSENT_POLL_MS ? false : CONSENT_POLL_MS;
}

export function useConnectionRuns(
  orgId: number,
  access: OrgFeatureAccess,
  connectionId: number,
  enabled = true,
): UseQueryResult<RunPage> {
  return useQuery({
    queryKey: connectionKeys.runs(orgId, access.viewerPk, connectionId),
    queryFn: ({ signal }) =>
      listConnectionRuns(orgId, connectionId, null, signal),
    enabled: enabled && canManageConnections(access),
  });
}

export const RUN_POLL_MS = 2000;
export const ACTIVE_RUN_STATES: readonly RunState[] = [
  'queued',
  'running',
  'partial',
];

export function isActiveRun(state: RunState | undefined): boolean {
  return state !== undefined && ACTIVE_RUN_STATES.includes(state);
}

function pageVisible(): boolean {
  return (
    typeof document === 'undefined' || document.visibilityState === 'visible'
  );
}

/** Poll an unfinished run every 2s while the page is visible; stop otherwise. */
export function runPollInterval(
  run: ConnectionRun | undefined,
  failed = false,
): number | false {
  if (failed || !pageVisible() || !isActiveRun(run?.state)) return false;
  return RUN_POLL_MS;
}

export function useConnectionRun(
  orgId: number,
  access: OrgFeatureAccess,
  connectionId: number,
  runId: string | null,
): UseQueryResult<ConnectionRun> {
  return useQuery({
    queryKey: connectionKeys.run(
      orgId,
      access.viewerPk,
      connectionId,
      runId ?? '',
    ),
    queryFn: ({ signal }) =>
      getConnectionRun(orgId, connectionId, runId ?? '', signal),
    enabled: runId != null && canManageConnections(access),
    refetchInterval: (query) =>
      runPollInterval(query.state.data, query.state.status === 'error'),
    refetchIntervalInBackground: false,
  });
}

export function useConnectionDeliveries(
  orgId: number,
  access: OrgFeatureAccess,
  connectionId: number,
  state: DeliveryState | null,
  enabled = true,
): UseQueryResult<DeliveryPage> {
  return useQuery({
    queryKey: connectionKeys.deliveries(
      orgId,
      access.viewerPk,
      connectionId,
      state,
    ),
    queryFn: ({ signal }) =>
      listConnectionDeliveries(
        orgId,
        connectionId,
        state ? { state } : {},
        signal,
      ),
    enabled: enabled && canManageConnections(access),
  });
}

export function usePromotionStream(
  orgId: number,
  access: OrgFeatureAccess,
  enabled = true,
): UseQueryResult<PromotionStream> {
  return useQuery({
    queryKey: connectionKeys.promotionStream(orgId, access.viewerPk),
    queryFn: ({ signal }) => getPromotionStream(orgId, signal),
    enabled: enabled && canManageConnections(access),
  });
}

export function usePromotionOutbox(
  orgId: number,
  access: OrgFeatureAccess,
  connectionId: number,
  enabled = true,
): UseQueryResult<PromotionOutbox> {
  return useQuery({
    queryKey: connectionKeys.promotionOutbox(
      orgId,
      access.viewerPk,
      connectionId,
    ),
    queryFn: ({ signal }) => getPromotionOutbox(orgId, connectionId, signal),
    enabled: enabled && canManageConnections(access),
  });
}

function storeConnection(
  queryClient: QueryClient,
  orgId: number,
  viewerPk: number | null,
  row: ApiConnection,
): Promise<void> {
  queryClient.setQueryData(connectionKeys.detail(orgId, viewerPk, row.id), row);
  queryClient.setQueryData<ApiConnection[]>(
    connectionKeys.list(orgId, viewerPk),
    (rows) => rows?.map((r) => (r.id === row.id ? row : r)),
  );
  return queryClient.invalidateQueries({
    queryKey: connectionKeys.list(orgId, viewerPk),
  });
}

function refreshKeys(
  queryClient: QueryClient,
  orgId: number,
  viewerPk: number | null,
): Promise<void> {
  return queryClient.invalidateQueries({
    queryKey: apiTokenKeys.tokens(orgId, viewerPk),
  });
}

/**
 * Carries a write-only credential into one request. It serializes as null and
 * empties once read, so mutation variables never retain the plaintext.
 */
export class WriteOnlyCredential {
  #value: string | null;

  constructor(value: string) {
    this.#value = value;
  }

  take(): string | null {
    const value = this.#value;
    this.#value = null;
    return value;
  }

  toJSON(): null {
    return null;
  }
}

/** Moves the outbound credential out of a body into a WriteOnlyCredential. */
export function splitCredential<T extends { outbound_credential?: string }>(
  body: T,
): [Omit<T, 'outbound_credential'>, WriteOnlyCredential | undefined] {
  const { outbound_credential, ...rest } = body;
  return [
    rest,
    outbound_credential
      ? new WriteOnlyCredential(outbound_credential)
      : undefined,
  ];
}

function withCredential<T extends object>(
  body: T,
  credential: WriteOnlyCredential | undefined,
): T & { outbound_credential?: string } {
  const value = credential?.take();
  return value ? { ...body, outbound_credential: value } : body;
}

export interface CreateConnectionInput {
  body: Omit<ConnectionCreate, 'outbound_credential'>;
  credential?: WriteOnlyCredential;
}

export function useCreateConnection(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<ApiConnection, unknown, CreateConnectionInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ body, credential }) =>
      createConnection(orgId, withCredential(body, credential)),
    onSuccess: (row) =>
      storeConnection(queryClient, orgId, access.viewerPk, row),
  });
}

export interface UpdateConnectionInput {
  connectionId: number;
  patch: Omit<ConnectionPatch, 'outbound_credential'>;
  credential?: WriteOnlyCredential;
}

export function useUpdateConnection(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<ApiConnection, unknown, UpdateConnectionInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ connectionId, patch, credential }) =>
      updateConnection(orgId, connectionId, withCredential(patch, credential)),
    onSuccess: (row) =>
      Promise.all([
        storeConnection(queryClient, orgId, access.viewerPk, row),
        refreshKeys(queryClient, orgId, access.viewerPk),
      ]),
  });
}

export function useArchiveConnection(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<ApiConnection, unknown, number> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectionId) => archiveConnection(orgId, connectionId),
    onSuccess: (row) =>
      Promise.all([
        storeConnection(queryClient, orgId, access.viewerPk, row),
        refreshKeys(queryClient, orgId, access.viewerPk),
      ]),
  });
}

export function useRevokeConnectionKey(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<ApiConnection, unknown, number> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectionId) => revokeConnectionKey(orgId, connectionId),
    onSuccess: (row) =>
      Promise.all([
        storeConnection(queryClient, orgId, access.viewerPk, row),
        refreshKeys(queryClient, orgId, access.viewerPk),
      ]),
  });
}

export interface IssueConnectionKeyInput extends IssueKeyOptions {
  connectionId: number;
}

/**
 * Issues or rotates a key. The raw key reaches only `onSecret`; mutation data
 * and variables hold redacted metadata, so no cache ever sees it.
 */
export function useIssueConnectionKey(
  orgId: number,
  access: OrgFeatureAccess,
  onSecret: (key: IssuedKey) => void,
): UseMutationResult<ApiConnection, unknown, IssueConnectionKeyInput> {
  const queryClient = useQueryClient();
  const secretRef = useRef(onSecret);
  useEffect(() => {
    secretRef.current = onSecret;
  }, [onSecret]);
  return useMutation({
    mutationFn: ({ connectionId, ...options }) =>
      issueConnectionKey(orgId, connectionId, options, (key) =>
        secretRef.current(key),
      ),
    onSuccess: (row) =>
      Promise.all([
        storeConnection(queryClient, orgId, access.viewerPk, row),
        refreshKeys(queryClient, orgId, access.viewerPk),
      ]),
  });
}

/**
 * Cancels and drops connection queries of a scope the viewer has left: a
 * previous org or viewer, or the current one once access is gone.
 */
export function useConnectionQueryHygiene(
  orgId: number,
  access: OrgFeatureAccess,
): void {
  const queryClient = useQueryClient();
  const allowed = canManageConnections(access);
  const viewerPk = access.viewerPk;
  const previous = useRef({ orgId, viewerPk });
  useEffect(() => {
    const drop = (scopeOrg: number, scopeViewer: number | null): void => {
      const queryKey = connectionKeys.all(scopeOrg, scopeViewer);
      void queryClient.cancelQueries({ queryKey });
      queryClient.removeQueries({ queryKey });
    };
    const prior = previous.current;
    if (prior.orgId !== orgId || prior.viewerPk !== viewerPk) {
      drop(prior.orgId, prior.viewerPk);
    }
    if (!allowed) drop(orgId, viewerPk);
    previous.current = { orgId, viewerPk };
  }, [queryClient, orgId, viewerPk, allowed]);
}

function refreshConnection(
  queryClient: QueryClient,
  orgId: number,
  viewerPk: number | null,
  connectionId: number,
): Promise<void> {
  return Promise.all([
    queryClient.invalidateQueries({
      queryKey: connectionKeys.detail(orgId, viewerPk, connectionId),
    }),
    queryClient.invalidateQueries({
      queryKey: connectionKeys.list(orgId, viewerPk),
      exact: true,
    }),
  ]).then(() => undefined);
}

export interface TestConnectionInput {
  connectionId: number;
  direction: TestDirection;
}

/** Resolves to the queued test run's ID. */
export function useTestConnection(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<string, unknown, TestConnectionInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ connectionId, direction }) =>
      testConnection(orgId, connectionId, direction),
    onSuccess: (_, { connectionId }) =>
      refreshConnection(queryClient, orgId, access.viewerPk, connectionId),
  });
}

export function usePullNow(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<ConnectionRun, unknown, number> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectionId) => pullConnection(orgId, connectionId),
    onSuccess: (_, connectionId) =>
      refreshConnection(queryClient, orgId, access.viewerPk, connectionId),
  });
}

export interface DeliveryRecoveryInput {
  connectionId: number;
  configVersion: number;
}

export function useResumeDeliveries(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<number, unknown, DeliveryRecoveryInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ connectionId, configVersion }) =>
      resumeConnectionDeliveries(orgId, connectionId, configVersion),
    onSuccess: (_, { connectionId }) =>
      refreshConnection(queryClient, orgId, access.viewerPk, connectionId),
  });
}

export function useResyncDeliveries(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<number, unknown, DeliveryRecoveryInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ connectionId, configVersion }) =>
      resyncConnectionDeliveries(orgId, connectionId, configVersion),
    onSuccess: (_, { connectionId }) =>
      refreshConnection(queryClient, orgId, access.viewerPk, connectionId),
  });
}

export interface PromotionBindingInput {
  connectionId: number;
  events: PromotionEventBinding[];
}

export function useSetPromotionBinding(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<PromotionStream, unknown, PromotionBindingInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ connectionId, events }) =>
      setPromotionBinding(orgId, connectionId, events),
    onSuccess: (stream, { connectionId }) => {
      queryClient.setQueryData(
        connectionKeys.promotionStream(orgId, access.viewerPk),
        stream,
      );
      return refreshConnection(
        queryClient,
        orgId,
        access.viewerPk,
        connectionId,
      );
    },
  });
}

export function useResumePromotion(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<number, unknown, number> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectionId) => resumePromotionOutbox(orgId, connectionId),
    onSuccess: (_, connectionId) =>
      refreshConnection(queryClient, orgId, access.viewerPk, connectionId),
  });
}

export interface SendBacklogInput {
  connectionId: number;
  confirmedCount: number;
}

export function useSendPromotionBacklog(
  orgId: number,
  access: OrgFeatureAccess,
): UseMutationResult<number, unknown, SendBacklogInput> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ connectionId, confirmedCount }) =>
      sendPromotionBacklog(orgId, connectionId, confirmedCount),
    onSettled: (_, __, { connectionId }) =>
      refreshConnection(queryClient, orgId, access.viewerPk, connectionId),
  });
}

export function useRequestDestinationConsent(
  orgId: number,
  connectionId: number,
): UseMutationResult<ApiConnection, unknown, ConsentChallengeRequest> {
  const queryClient = useQueryClient();
  const viewerPk = useUserStore((state) => state.currentUser?.pk ?? null);
  return useMutation({
    mutationFn: (body) => requestDestinationConsent(orgId, connectionId, body),
    onSuccess: (row) => storeConnection(queryClient, orgId, viewerPk, row),
    onError: (error) => {
      if (error instanceof ZodError) {
        log.error('destination_consent_contract_failed', {
          system: 'org',
          subsystem: 'api_connections',
          orgId,
          connectionId,
        });
        toast.error(
          'DraftForge received an invalid consent response. Reload and try again.',
        );
        return;
      }
      const code = connectionErrorCode(error);
      toast.error(
        code
          ? connectionErrorMessage(code)
          : (extractApiError(error) ??
              'Could not request destination consent.'),
      );
    },
  });
}
