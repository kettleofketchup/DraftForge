import { useMutation, useQueryClient } from '@tanstack/react-query';
import { orgUsersQueryKey } from '~/components/organization/hooks/useOrgUsersQuery';
import { setMemberProof, type ProofMetric } from './api';

export interface MemberProofVars {
  userPk: number;
  metric: ProofMetric;
  valid: boolean;
  /** The screenshot staff saw; the backend refuses if it has changed. */
  screenshot?: string;
}

export function useSetMemberProof(orgId: number, eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ userPk, metric, valid, screenshot }: MemberProofVars) =>
      setMemberProof(orgId, userPk, {
        metric,
        valid,
        event_id: eventId,
        screenshot,
      }),
    onSettled: () => {
      void queryClient.invalidateQueries({
        queryKey: ['event-signups', eventId],
      });
      void queryClient.invalidateQueries({ queryKey: ['event', eventId] });
      void queryClient.invalidateQueries({ queryKey: orgUsersQueryKey(orgId) });
    },
  });
}
