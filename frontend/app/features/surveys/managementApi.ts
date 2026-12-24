import { z } from 'zod';
import api from '~/components/api/axios';
import {
  EventSurveysResultSchema,
  SurveyDeliveriesPageSchema,
  SurveyInstanceResultSchema,
  SurveyMutationResultSchema,
  SurveyResultsPageSchema,
  SurveySummarySchema,
  TemplateResultSchema,
  type EventRevisionBody,
  type EventSelectionBody,
  type FutureInvitationsBody,
  type ResumeSurveyExportBody,
  type TemplateArchiveBody,
  type TemplatePublishBody,
} from './api.generated';
const org = (id: number) => `/surveys/organizations/${id}/templates/`;
const survey = (id: string) => `/surveys/${encodeURIComponent(id)}/`;
const privateRequest = { sensitiveData: true } as const;
export async function getSurveyTemplates(orgId: number, signal?: AbortSignal) {
  return z
    .array(TemplateResultSchema)
    .parse((await api.get(org(orgId), { ...privateRequest, signal })).data);
}
export async function publishSurveyTemplate(
  orgId: number,
  id: string | null,
  body: TemplatePublishBody,
) {
  return TemplateResultSchema.parse(
    (
      await api.post(
        id ? `${org(orgId)}${encodeURIComponent(id)}/` : org(orgId),
        body,
        privateRequest,
      )
    ).data,
  );
}
export async function archiveSurveyTemplate(
  orgId: number,
  id: string,
  body: TemplateArchiveBody,
) {
  return TemplateResultSchema.parse(
    (
      await api.delete(`${org(orgId)}${encodeURIComponent(id)}/`, {
        ...privateRequest,
        data: body,
      })
    ).data,
  );
}
export async function getEventSurveys(eventId: number, signal?: AbortSignal) {
  return EventSurveysResultSchema.parse(
    (
      await api.get(`/surveys/events/${eventId}/`, {
        ...privateRequest,
        signal,
      })
    ).data,
  );
}
export async function setSurveySelection(
  eventId: number,
  body: EventSelectionBody,
) {
  return EventSurveysResultSchema.parse(
    (await api.put(`/surveys/events/${eventId}/`, body, privateRequest)).data,
  );
}
export async function publishActiveSurvey(id: string, body: EventRevisionBody) {
  return SurveyInstanceResultSchema.parse(
    (await api.post(`${survey(id)}revision/`, body, privateRequest)).data,
  );
}
export async function closeSurvey(id: string) {
  return SurveyInstanceResultSchema.parse(
    (await api.post(`${survey(id)}close/`, {}, privateRequest)).data,
  );
}
export async function setSurveyInvitations(
  id: string,
  body: FutureInvitationsBody,
) {
  return SurveyInstanceResultSchema.parse(
    (await api.patch(`${survey(id)}invitations/`, body, privateRequest)).data,
  );
}
export async function getSurveyResults(
  id: string,
  cursor: string | null = null,
  signal?: AbortSignal,
) {
  return SurveyResultsPageSchema.parse(
    (
      await api.get(`${survey(id)}results/`, {
        ...privateRequest,
        signal,
        params: cursor ? { cursor } : {},
      })
    ).data,
  );
}
export async function getSurveySummary(id: string, signal?: AbortSignal) {
  return SurveySummarySchema.parse(
    (await api.get(`${survey(id)}summary/`, { ...privateRequest, signal }))
      .data,
  );
}
export async function getSurveyDeliveries(
  id: string,
  cursor: string | null = null,
  signal?: AbortSignal,
) {
  return SurveyDeliveriesPageSchema.parse(
    (
      await api.get(`${survey(id)}deliveries/`, {
        ...privateRequest,
        signal,
        params: cursor ? { cursor } : {},
      })
    ).data,
  );
}
export async function resumeSurveyExport(
  id: string,
  delivery: string,
  body: ResumeSurveyExportBody,
) {
  return SurveyMutationResultSchema.parse(
    (
      await api.post(
        `${survey(id)}deliveries/${encodeURIComponent(delivery)}/resume/`,
        body,
        privateRequest,
      )
    ).data,
  );
}
