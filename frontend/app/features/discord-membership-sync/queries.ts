import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { organizationQueryKey } from '~/components/organization/hooks/useOrganization';
import { organizationsQueryKey } from '~/components/organization/hooks/useOrganizations';
import { useUserStore } from '~/store/userStore';
import {
  getMembershipSync,
  patchMembershipSync,
  reconcileMembershipSync,
} from './api';
import { membershipSyncKeys } from './queryKeys';
import type {
  MembershipSyncPatch,
  MembershipSyncReconcile,
  MembershipSyncStatus,
} from './schemas';

function observation(status: MembershipSyncStatus): string {
  return JSON.stringify([status.last_success_at, status.summary]);
}
function invalidateMembers(
  client: QueryClient,
  orgId: number,
  viewerPk: number | null,
): void {
  void client.invalidateQueries({ queryKey: organizationQueryKey(orgId) });
  void client.invalidateQueries({ queryKey: organizationsQueryKey });
  if (viewerPk !== null) {
    void client.invalidateQueries({ queryKey: ['user', viewerPk] });
    void client.invalidateQueries({ queryKey: ['userProfile', viewerPk] });
    void useUserStore.getState().getCurrentUser();
  }
}
export function useMembershipSyncStatus(
  orgId: number,
  { enabled }: { enabled: boolean },
) {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const client = useQueryClient();
  const [visible, setVisible] = useState(
    () =>
      typeof document !== 'undefined' && document.visibilityState === 'visible',
  );
  useEffect(() => {
    const onVisibility = () =>
      setVisible(document.visibilityState === 'visible');
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);
  const query = useQuery({
    queryKey: membershipSyncKeys.status(orgId, viewerPk),
    queryFn: () => getMembershipSync(orgId),
    enabled,
    refetchOnWindowFocus: true,
    refetchIntervalInBackground: false,
    refetchInterval: (q) =>
      enabled &&
      visible &&
      (q.state.data?.enabled ||
        ['pending', 'queued', 'syncing'].includes(q.state.data?.state ?? ''))
        ? 5000
        : false,
  });
  const previous = useRef<{ scope: string; value: string } | null>(null);
  useEffect(() => {
    if (!query.data) return;
    const scope = `${orgId}:${viewerPk}`;
    const value = observation(query.data);
    if (previous.current?.scope === scope && previous.current.value !== value)
      invalidateMembers(client, orgId, viewerPk);
    previous.current = { scope, value };
  }, [query.data, orgId, viewerPk, client]);
  return query;
}
function useSyncMutation<T>(
  orgId: number,
  mutationFn: (body: T) => Promise<MembershipSyncStatus>,
) {
  const client = useQueryClient();
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const key = membershipSyncKeys.status(orgId, viewerPk);
  return useMutation({
    mutationFn,
    onSuccess: (data) => {
      const old = client.getQueryData<MembershipSyncStatus>(key);
      client.setQueryData(key, data);
      void client.invalidateQueries({
        queryKey: [...membershipSyncKeys.all, orgId],
      });
      if (old && observation(old) !== observation(data))
        invalidateMembers(client, orgId, viewerPk);
    },
    onError: () => {
      void client.invalidateQueries({ queryKey: key });
    },
  });
}
export function useSetMembershipSync(orgId: number) {
  return useSyncMutation(orgId, (body: MembershipSyncPatch) =>
    patchMembershipSync(orgId, body),
  );
}
export function useReconcileMembershipSync(orgId: number) {
  return useSyncMutation(orgId, (body: MembershipSyncReconcile) =>
    reconcileMembershipSync(orgId, body),
  );
}
