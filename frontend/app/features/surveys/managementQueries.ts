import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { ZodError } from 'zod';
import { getLogger } from '~/lib/logger';
import type { SurveyAccess } from './access';
import type {
  EventRevisionBody,
  EventSelectionBody,
  ResumeSurveyExportBody,
  TemplatePublishBody,
} from './api.generated';
import * as api from './managementApi';
import { surveySessionVersion, surveyViewer } from './queries';
import { surveyKeys } from './queryKeys';
const log = getLogger('surveys.management');
async function contractResult<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    if (error instanceof ZodError) log.error('survey_contract_invalid');
    throw error;
  }
}
export const managementKeys = {
  org: (a: SurveyAccess) =>
    [...surveyKeys.viewer(a.viewerPk), 'organization', a.orgId] as const,
  resource: (
    a: SurveyAccess,
    kind: string,
    id: string | number,
    cursor: string | null = null,
  ) => [...managementKeys.org(a), kind, id, cursor] as const,
};
function allowed(a: SurveyAccess, admin = false) {
  return (
    a.orgId > 0 &&
    a.viewerPk !== null &&
    surveyViewer() === a.viewerPk &&
    (admin ? a.canManage : a.canRead)
  );
}
function useManagementQuery<T>(
  a: SurveyAccess,
  kind: string,
  id: string | number,
  enabled: boolean,
  admin: boolean,
  fetcher: (signal: AbortSignal) => Promise<T>,
  cursor: string | null = null,
) {
  const client = useQueryClient();
  const current = useRef(a);
  current.current = a;
  useEffect(() => {
    if (!allowed(a, admin)) {
      const queryKey = managementKeys.resource(a, kind, id, cursor);
      void client.cancelQueries({ queryKey });
      client.removeQueries({ queryKey });
    }
  }, [
    a.orgId,
    a.viewerPk,
    a.canRead,
    a.canManage,
    admin,
    client,
    kind,
    id,
    cursor,
  ]);
  return useQuery({
    queryKey: managementKeys.resource(a, kind, id, cursor),
    enabled: enabled && !!id && allowed(a, admin),
    retry: false,
    gcTime: 0,
    queryFn: async ({ signal }) => {
      if (!allowed(current.current, admin))
        throw new Error('Survey access changed.');
      const epoch = surveySessionVersion();
      const data = await contractResult(() => fetcher(signal));
      if (
        !allowed(current.current, admin) ||
        a.orgId !== current.current.orgId ||
        epoch !== surveySessionVersion() ||
        signal.aborted
      )
        throw new Error('Survey access changed.');
      return data;
    },
  });
}
export function useSurveyTemplates(
  orgId: number,
  a: SurveyAccess,
  enabled = true,
) {
  return useManagementQuery(
    a,
    'templates',
    orgId,
    enabled && orgId === a.orgId,
    true,
    (signal) => api.getSurveyTemplates(orgId, signal),
  );
}
export function useEventSurveys(id: number, a: SurveyAccess, enabled = true) {
  return useManagementQuery(a, 'event', id, enabled, false, (signal) =>
    api.getEventSurveys(id, signal),
  );
}
export function useSurveyResults(
  id: string,
  a: SurveyAccess,
  enabled = true,
  cursor: string | null = null,
) {
  return useManagementQuery(
    a,
    'results',
    id,
    enabled,
    false,
    (signal) => api.getSurveyResults(id, cursor, signal),
    cursor,
  );
}
export function useSurveySummary(id: string, a: SurveyAccess, enabled = true) {
  return useManagementQuery(a, 'summary', id, enabled, false, (signal) =>
    api.getSurveySummary(id, signal),
  );
}
export function useSurveyDeliveries(
  id: string,
  a: SurveyAccess,
  enabled = true,
  cursor: string | null = null,
) {
  return useManagementQuery(
    a,
    'deliveries',
    id,
    enabled,
    true,
    (signal) => api.getSurveyDeliveries(id, cursor, signal),
    cursor,
  );
}
function useManagementMutation<T, R>(
  a: SurveyAccess,
  fn: (body: T) => Promise<R>,
) {
  const client = useQueryClient();
  const current = useRef(a);
  current.current = a;
  return useMutation({
    mutationKey: [...managementKeys.org(a), 'mutate'],
    gcTime: 0,
    retry: false,
    mutationFn: async (body: T) => {
      const epoch = surveySessionVersion();
      const valid = () =>
        allowed(a, true) &&
        allowed(current.current, true) &&
        a.orgId === current.current.orgId &&
        a.viewerPk === current.current.viewerPk &&
        epoch === surveySessionVersion();
      if (!valid()) throw new Error('Survey access changed.');
      const result = await contractResult(() => fn(body));
      if (!valid()) throw new Error('Survey access changed.');
      return result;
    },
    onSettled: async () => {
      if (allowed(current.current))
        await Promise.all([
          client.invalidateQueries({ queryKey: managementKeys.org(a) }),
          client.invalidateQueries({
            queryKey: surveyKeys.pending(a.viewerPk),
          }),
        ]);
    },
  });
}
export function usePublishSurveyTemplate(a: SurveyAccess) {
  return useManagementMutation(
    a,
    (b: { id: string | null; body: TemplatePublishBody }) =>
      api.publishSurveyTemplate(a.orgId, b.id, b.body),
  );
}
export function useArchiveSurveyTemplate(a: SurveyAccess) {
  return useManagementMutation(a, (b: { id: string; version: number }) =>
    api.archiveSurveyTemplate(a.orgId, b.id, { expected_version: b.version }),
  );
}
export function useSetSurveySelection(id: number, a: SurveyAccess) {
  return useManagementMutation(a, (b: EventSelectionBody) =>
    api.setSurveySelection(id, b),
  );
}
export function usePublishActiveSurvey(id: string, a: SurveyAccess) {
  return useManagementMutation(a, (b: EventRevisionBody) =>
    api.publishActiveSurvey(id, b),
  );
}
export function useCloseSurvey(id: string, a: SurveyAccess) {
  return useManagementMutation(a, (_body: void) => api.closeSurvey(id));
}
export function useSetSurveyInvitations(id: string, a: SurveyAccess) {
  return useManagementMutation(a, (enabled: boolean) =>
    api.setSurveyInvitations(id, { enabled }),
  );
}
export function useResumeSurveyExport(id: string, a: SurveyAccess) {
  return useManagementMutation(
    a,
    (b: { delivery: string; body: ResumeSurveyExportBody }) =>
      api.resumeSurveyExport(id, b.delivery, b.body),
  );
}
