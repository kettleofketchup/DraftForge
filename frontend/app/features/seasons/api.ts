import api from '~/components/api/axios';
import {
  DivisionOutSchema,
  EligibleUsersOutSchema,
  SeasonDetailSchema,
  SeasonListOutSchema,
  SeasonMatchListSchema,
  SeasonTeamListSchema,
  SeasonTeamOutSchema,
  StandingsOutSchema,
  type DivisionAssign,
  type DivisionCreate,
  type DivisionOut,
  type DivisionUpdate,
  type EligibleUsersOut,
  type MemberAdd,
  type MemberRoleChange,
  type SeasonCreate,
  type SeasonDetail,
  type SeasonListOut,
  type SeasonMatchFilters,
  type SeasonMatchOut,
  type SeasonTeamOut,
  type SeasonUpdatePatch,
  type StandingsOut,
  type TeamDecision,
  type TeamRegistration,
  type TeamRename,
  type TransitionRequest,
} from './schemas';

export async function getLeagueSeasons(
  leagueId: number,
  signal?: AbortSignal,
): Promise<SeasonListOut> {
  const response = await api.get(`/leagues/${leagueId}/seasons/`, { signal });
  return SeasonListOutSchema.parse(response.data);
}

export async function getSeason(
  seasonId: number,
  signal?: AbortSignal,
): Promise<SeasonDetail> {
  const response = await api.get(`/seasons/${seasonId}/`, { signal });
  return SeasonDetailSchema.parse(response.data);
}

export async function getSeasonTeams(
  seasonId: number,
  signal?: AbortSignal,
): Promise<SeasonTeamOut[]> {
  const response = await api.get(`/seasons/${seasonId}/teams/`, { signal });
  return SeasonTeamListSchema.parse(response.data);
}

export async function getSeasonMatches(
  seasonId: number,
  filters: SeasonMatchFilters = {},
  signal?: AbortSignal,
): Promise<SeasonMatchOut[]> {
  const response = await api.get(`/seasons/${seasonId}/matches/`, {
    params: filters,
    signal,
  });
  return SeasonMatchListSchema.parse(response.data);
}

export async function getSeasonStandings(
  seasonId: number,
  signal?: AbortSignal,
): Promise<StandingsOut> {
  const response = await api.get(`/seasons/${seasonId}/standings/`, {
    signal,
  });
  return StandingsOutSchema.parse(response.data);
}

export async function createSeason(
  leagueId: number,
  body: SeasonCreate,
): Promise<SeasonDetail> {
  const response = await api.post(`/leagues/${leagueId}/seasons/`, body);
  return SeasonDetailSchema.parse(response.data);
}

export async function updateSeason(
  seasonId: number,
  body: SeasonUpdatePatch,
): Promise<SeasonDetail> {
  const response = await api.patch(`/seasons/${seasonId}/`, body);
  return SeasonDetailSchema.parse(response.data);
}

export async function transitionSeason(
  seasonId: number,
  body: TransitionRequest,
): Promise<SeasonDetail> {
  const response = await api.post(`/seasons/${seasonId}/transition/`, body);
  return SeasonDetailSchema.parse(response.data);
}

export async function decideTeam(
  seasonId: number,
  teamId: number,
  body: TeamDecision,
): Promise<SeasonTeamOut> {
  const response = await api.post(
    `/seasons/${seasonId}/teams/${teamId}/decision/`,
    body,
  );
  return SeasonTeamOutSchema.parse(response.data);
}

export async function assignTeamDivision(
  seasonId: number,
  teamId: number,
  body: DivisionAssign,
): Promise<SeasonTeamOut> {
  const response = await api.post(
    `/seasons/${seasonId}/teams/${teamId}/division/`,
    body,
  );
  return SeasonTeamOutSchema.parse(response.data);
}

export async function createDivision(
  seasonId: number,
  body: DivisionCreate,
): Promise<DivisionOut> {
  const response = await api.post(`/seasons/${seasonId}/divisions/`, body);
  return DivisionOutSchema.parse(response.data);
}

export async function updateDivision(
  seasonId: number,
  divisionId: number,
  body: Partial<DivisionUpdate>,
): Promise<DivisionOut> {
  const response = await api.patch(
    `/seasons/${seasonId}/divisions/${divisionId}/`,
    body,
  );
  return DivisionOutSchema.parse(response.data);
}

export async function deleteDivision(
  seasonId: number,
  divisionId: number,
): Promise<void> {
  await api.delete(`/seasons/${seasonId}/divisions/${divisionId}/`);
}

export async function getEligibleUsers(
  seasonId: number,
  q: string,
  signal?: AbortSignal,
): Promise<EligibleUsersOut> {
  const response = await api.get(`/seasons/${seasonId}/eligible-users/`, {
    params: { q },
    signal,
  });
  return EligibleUsersOutSchema.parse(response.data);
}

export async function registerTeam(
  seasonId: number,
  body: TeamRegistration,
): Promise<SeasonTeamOut> {
  const response = await api.post(`/seasons/${seasonId}/teams/`, body);
  return SeasonTeamOutSchema.parse(response.data);
}

export async function renameTeam(
  seasonId: number,
  teamId: number,
  body: TeamRename,
): Promise<SeasonTeamOut> {
  const response = await api.patch(
    `/seasons/${seasonId}/teams/${teamId}/`,
    body,
  );
  return SeasonTeamOutSchema.parse(response.data);
}

export async function addTeamMember(
  seasonId: number,
  teamId: number,
  body: MemberAdd,
): Promise<SeasonTeamOut> {
  const response = await api.post(
    `/seasons/${seasonId}/teams/${teamId}/members/`,
    body,
  );
  return SeasonTeamOutSchema.parse(response.data);
}

export async function changeMemberRole(
  seasonId: number,
  teamId: number,
  userId: number,
  body: MemberRoleChange,
): Promise<SeasonTeamOut> {
  const response = await api.patch(
    `/seasons/${seasonId}/teams/${teamId}/members/${userId}/`,
    body,
  );
  return SeasonTeamOutSchema.parse(response.data);
}

export async function removeTeamMember(
  seasonId: number,
  teamId: number,
  userId: number,
): Promise<void> {
  await api.delete(`/seasons/${seasonId}/teams/${teamId}/members/${userId}/`);
}

export async function withdrawTeam(
  seasonId: number,
  teamId: number,
): Promise<SeasonTeamOut> {
  const response = await api.post(
    `/seasons/${seasonId}/teams/${teamId}/withdraw/`,
    {},
  );
  return SeasonTeamOutSchema.parse(response.data);
}
