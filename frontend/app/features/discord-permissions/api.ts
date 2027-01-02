import api from '~/components/api/axios';
import {
  PermissionChecksResponseSchema,
  type ManagementDraft,
  type PermissionChecksRequest,
  type PermissionChecksResponse,
} from './schemas';

export async function postOrgPermissionChecks(
  orgId: number,
  body: PermissionChecksRequest,
  signal?: AbortSignal,
): Promise<PermissionChecksResponse> {
  const { data } = await api.post(
    `/discord/organizations/${orgId}/permission-checks/`,
    body,
    { signal },
  );
  return PermissionChecksResponseSchema.parse(data);
}

/** The server is the one of the league's own organization. */
export async function postLeagueSeasonPermissionChecks(
  leagueId: number,
  body: PermissionChecksRequest,
  signal?: AbortSignal,
): Promise<PermissionChecksResponse> {
  const { data } = await api.post(
    `/leagues/${leagueId}/seasons/discord/permission-checks/`,
    body,
    { signal },
  );
  return PermissionChecksResponseSchema.parse(data);
}

export async function getEventPermissionChecks(
  eventId: number,
  refresh = false,
  signal?: AbortSignal,
): Promise<PermissionChecksResponse> {
  const { data } = await api.get(`/events/${eventId}/permission-checks/`, {
    params: { refresh },
    signal,
  });
  return PermissionChecksResponseSchema.parse(data);
}

export async function postEventPermissionChecks(
  eventId: number,
  body: PermissionChecksRequest,
  signal?: AbortSignal,
): Promise<PermissionChecksResponse> {
  const { data } = await api.post(
    `/events/${eventId}/permission-checks/`,
    body,
    { signal },
  );
  return PermissionChecksResponseSchema.parse(data);
}

export async function getOrgManagementChecks(
  orgId: number,
  refresh = false,
  signal?: AbortSignal,
): Promise<PermissionChecksResponse> {
  const { data } = await api.get(
    `/discord/organizations/${orgId}/server-management/checks/`,
    { params: { refresh }, signal },
  );
  return PermissionChecksResponseSchema.parse(data);
}

export async function postOrgManagementChecks(
  orgId: number,
  draft: ManagementDraft,
  refresh = false,
  signal?: AbortSignal,
): Promise<PermissionChecksResponse> {
  const { data } = await api.post(
    `/discord/organizations/${orgId}/server-management/checks/`,
    { ...draft, refresh },
    { signal },
  );
  return PermissionChecksResponseSchema.parse(data);
}
