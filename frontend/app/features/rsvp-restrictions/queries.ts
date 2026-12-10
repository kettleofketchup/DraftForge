import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryResult,
} from '@tanstack/react-query';
import { useCallback, useMemo } from 'react';
import {
  addMemberRestriction,
  getMemberRestrictions,
  getOrgRestrictions,
  liftMemberRestriction,
} from './api';
import type {
  ActiveRestriction,
  AddRestrictionBody,
  MemberRestrictions,
} from './schemas';

export const rsvpRestrictionKeys = {
  all: ['rsvp-restrictions'] as const,
  org: (orgId: number) => [...rsvpRestrictionKeys.all, 'org', orgId] as const,
  member: (orgId: number, userId: number) =>
    [...rsvpRestrictionKeys.all, 'member', orgId, userId] as const,
};

/** Active restrictions in the org; only org staff may read them. */
export function useOrgRsvpRestrictions(
  orgId: number | null | undefined,
  enabled: boolean,
): UseQueryResult<ActiveRestriction[]> {
  return useQuery({
    queryKey: rsvpRestrictionKeys.org(orgId ?? 0),
    queryFn: () => getOrgRestrictions(orgId!),
    enabled: enabled && !!orgId,
    staleTime: 30_000,
  });
}

/** Lookup of a member's active restriction by user pk. */
export function useRsvpRestrictionLookup(
  orgId: number | null | undefined,
  enabled: boolean,
): (userId: number | null | undefined) => ActiveRestriction | undefined {
  const { data } = useOrgRsvpRestrictions(orgId, enabled);
  const byUser = useMemo(
    () => new Map((data ?? []).map((row) => [row.user_id, row])),
    [data],
  );
  return useCallback(
    (userId) => (userId == null ? undefined : byUser.get(userId)),
    [byUser],
  );
}

export function useMemberRsvpRestrictions(
  orgId: number,
  userId: number,
  enabled: boolean,
): UseQueryResult<MemberRestrictions> {
  return useQuery({
    queryKey: rsvpRestrictionKeys.member(orgId, userId),
    queryFn: () => getMemberRestrictions(orgId, userId),
    enabled,
  });
}

export function useRsvpRestrictionMutations(orgId: number, userId: number) {
  const queryClient = useQueryClient();
  const settle = () =>
    Promise.all([
      queryClient.invalidateQueries({
        queryKey: rsvpRestrictionKeys.org(orgId),
      }),
      queryClient.invalidateQueries({
        queryKey: rsvpRestrictionKeys.member(orgId, userId),
      }),
    ]);
  const add = useMutation({
    mutationFn: (body: AddRestrictionBody) =>
      addMemberRestriction(orgId, userId, body),
    onSettled: settle,
  });
  const lift = useMutation({
    mutationFn: (restrictionId: number) =>
      liftMemberRestriction(orgId, userId, restrictionId),
    onSettled: settle,
  });
  return { add, lift };
}
