import { z } from 'zod';
import api from '~/components/api/axios';
import {
  DraftResultSchema,
  InvitationResultSchema,
  SubmissionResultSchema,
  type DraftRequest,
  type SubmitRequest,
} from './schemas';

export * from './managementApi';

const invitationPath = (id: string) =>
  `/surveys/invitations/${encodeURIComponent(id)}/`;

export async function getPendingSurveys(signal?: AbortSignal) {
  const response = await api.get('/surveys/me/', {
    signal,
    sensitiveData: true,
  });
  return z.array(InvitationResultSchema).parse(response.data);
}
export async function getSurveyInvitation(
  invitationId: string,
  signal?: AbortSignal,
) {
  const response = await api.get(invitationPath(invitationId), {
    signal,
    sensitiveData: true,
  });
  return InvitationResultSchema.parse(response.data);
}
export async function putSurveyDraft(invitationId: string, body: DraftRequest) {
  const response = await api.put(
    `${invitationPath(invitationId)}draft/`,
    body,
    { sensitiveData: true },
  );
  return DraftResultSchema.parse(response.data);
}
export async function postSurveySubmission(
  invitationId: string,
  body: SubmitRequest,
) {
  const response = await api.post(
    `${invitationPath(invitationId)}submit/`,
    body,
    { sensitiveData: true },
  );
  return SubmissionResultSchema.parse(response.data);
}
