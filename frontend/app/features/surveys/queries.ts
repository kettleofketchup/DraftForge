import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { useUserStore } from '~/store/userStore';
import {
  getPendingSurveys,
  getSurveyInvitation,
  postSurveySubmission,
  putSurveyDraft,
} from './api';
import { surveyKeys } from './queryKeys';
import type { DraftRequest, InvitationResult, SubmitRequest } from './schemas';

let identityEpoch = 0;
export function surveySessionVersion() {
  return identityEpoch;
}
export function surveyViewer() {
  const state = useUserStore.getState();
  return state.hasHydrated && state.currentUserStatus === 'resolved'
    ? (state.currentUser?.pk ?? null)
    : null;
}
function requireViewer(viewerPk: number | null, epoch: number) {
  if (
    viewerPk === null ||
    surveyViewer() !== viewerPk ||
    epoch !== identityEpoch
  )
    throw new Error('Survey session changed.');
}
export function bindSurveyQueryHygiene(client: QueryClient): () => void {
  return useUserStore.subscribe((state, previous) => {
    if (
      state.currentUser?.pk === previous.currentUser?.pk &&
      state.currentUserStatus === previous.currentUserStatus &&
      state.hasHydrated === previous.hasHydrated
    )
      return;
    identityEpoch += 1;
    void client.cancelQueries({ queryKey: surveyKeys.all });
    client.removeQueries({ queryKey: surveyKeys.all });
    for (const mutation of client.getMutationCache().getAll()) {
      if (mutation.options.mutationKey?.[0] === 'surveys')
        client.getMutationCache().remove(mutation);
    }
  });
}
export function usePendingSurveys(viewerPk: number | null) {
  return useQuery({
    queryKey: surveyKeys.pending(viewerPk),
    gcTime: 0,
    retry: false,
    enabled: viewerPk !== null && surveyViewer() === viewerPk,
    queryFn: async ({ signal }) => {
      const epoch = identityEpoch;
      requireViewer(viewerPk, epoch);
      const data = await getPendingSurveys(signal);
      requireViewer(viewerPk, epoch);
      return data;
    },
  });
}
export function useSurveyInvitation(
  viewerPk: number | null,
  invitationId: string,
) {
  return useQuery({
    queryKey: surveyKeys.invitation(viewerPk, invitationId),
    gcTime: 0,
    retry: false,
    enabled: viewerPk !== null && surveyViewer() === viewerPk,
    queryFn: async ({ signal }) => {
      const epoch = identityEpoch;
      requireViewer(viewerPk, epoch);
      const data = await getSurveyInvitation(invitationId, signal);
      requireViewer(viewerPk, epoch);
      return data;
    },
  });
}
export function useSaveSurveyDraft(
  viewerPk: number | null,
  invitationId: string,
) {
  const client = useQueryClient();
  return useMutation({
    mutationKey: [...surveyKeys.viewer(viewerPk), 'save', invitationId],
    gcTime: 0,
    retry: false,
    mutationFn: async (body: DraftRequest) => {
      const epoch = identityEpoch;
      requireViewer(viewerPk, epoch);
      const saved = await putSurveyDraft(invitationId, body);
      requireViewer(viewerPk, epoch);
      client.setQueryData<InvitationResult>(
        surveyKeys.invitation(viewerPk, invitationId),
        (current) => (current ? { ...current, draft: saved } : undefined),
      );
      return saved;
    },
  });
}
export function useSubmitSurvey(viewerPk: number | null, invitationId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationKey: [...surveyKeys.viewer(viewerPk), 'submit', invitationId],
    gcTime: 0,
    retry: false,
    mutationFn: async (body: SubmitRequest) => {
      const epoch = identityEpoch;
      requireViewer(viewerPk, epoch);
      const result = await postSurveySubmission(invitationId, body);
      requireViewer(viewerPk, epoch);
      client.setQueryData<InvitationResult[]>(
        surveyKeys.pending(viewerPk),
        (rows) => rows?.filter((row) => row.invitation_id !== invitationId),
      );
      client.setQueryData<InvitationResult>(
        surveyKeys.invitation(viewerPk, invitationId),
        (current) =>
          current
            ? { ...current, submitted: true, can_respond: false, draft: null }
            : undefined,
      );
      await client.invalidateQueries({
        queryKey: surveyKeys.invitation(viewerPk, invitationId),
      });
      return result;
    },
  });
}
