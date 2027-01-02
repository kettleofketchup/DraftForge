import { isAxiosError } from 'axios';
import api from '~/components/api/axios';
import {
  discordChannelsResponseSchema,
  discordRolesResponseSchema,
  type DiscordChannel,
  type DiscordRole,
} from '~/components/api/eventsAPI';
import {
  DivisionOutSchema,
  EligibleUsersOutSchema,
  MyNotificationsOutSchema,
  NotificationOptionsOutSchema,
  ProposalOutSchema,
  SeasonDetailSchema,
  SeasonListOutSchema,
  SeasonMatchListSchema,
  SeasonMatchOutSchema,
  SeasonNotificationsOutSchema,
  SeasonSettingsOutSchema,
  SeasonTeamListSchema,
  SeasonTeamOutSchema,
  SeasonTemplateListOutSchema,
  SeasonTemplateOutSchema,
  StandingsOutSchema,
  type CancelRequest,
  type DivisionAssign,
  type DivisionCreate,
  type DivisionOut,
  type DivisionUpdate,
  type EligibleUsersOut,
  type MemberAdd,
  type MemberRoleChange,
  type MyNotificationsBody,
  type MyNotificationsOut,
  type NotificationConfig,
  type NotificationOptionsOut,
  type ProposalOut,
  type ReportRequest,
  type ReportResponseRequest,
  type RescheduleRequest,
  type RescheduleRespond,
  type ResultRequest,
  type SaveAsTemplate,
  type ScheduleGenerate,
  type ScheduleSet,
  type SeasonCreateBody,
  type SeasonDetail,
  type SeasonListOut,
  type SeasonMatchFilters,
  type SeasonMatchOut,
  type SeasonNotificationsOut,
  type SeasonSettingsBody,
  type SeasonSettingsOut,
  type SeasonTeamOut,
  type SeasonTemplateOut,
  type SeasonTemplateWrite,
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
  body: SeasonCreateBody,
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

export async function reportMatch(
  seasonId: number,
  matchId: number,
  body: ReportRequest,
): Promise<SeasonMatchOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/report/`,
    body,
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function respondReport(
  seasonId: number,
  matchId: number,
  body: ReportResponseRequest,
): Promise<SeasonMatchOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/report/respond/`,
    body,
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function confirmMatch(
  seasonId: number,
  matchId: number,
): Promise<SeasonMatchOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/confirm/`,
    {},
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function rejectReport(
  seasonId: number,
  matchId: number,
): Promise<SeasonMatchOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/reject-report/`,
    {},
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function enterResult(
  seasonId: number,
  matchId: number,
  body: ResultRequest,
): Promise<SeasonMatchOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/result/`,
    body,
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function cancelMatch(
  seasonId: number,
  matchId: number,
  body: CancelRequest,
): Promise<SeasonMatchOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/cancel/`,
    body,
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function setMatchTime(
  seasonId: number,
  matchId: number,
  body: ScheduleSet,
): Promise<SeasonMatchOut> {
  const response = await api.put(
    `/seasons/${seasonId}/matches/${matchId}/schedule/`,
    body,
  );
  return SeasonMatchOutSchema.parse(response.data);
}

export async function proposeReschedule(
  seasonId: number,
  matchId: number,
  body: RescheduleRequest,
): Promise<ProposalOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/reschedule/`,
    body,
  );
  return ProposalOutSchema.parse(response.data);
}

export async function respondReschedule(
  seasonId: number,
  matchId: number,
  proposalId: number,
  body: RescheduleRespond,
): Promise<ProposalOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/reschedule/${proposalId}/respond/`,
    body,
  );
  return ProposalOutSchema.parse(response.data);
}

export async function withdrawReschedule(
  seasonId: number,
  matchId: number,
  proposalId: number,
): Promise<ProposalOut> {
  const response = await api.post(
    `/seasons/${seasonId}/matches/${matchId}/reschedule/${proposalId}/withdraw/`,
    {},
  );
  return ProposalOutSchema.parse(response.data);
}

export async function generateRound(
  seasonId: number,
  body: ScheduleGenerate,
): Promise<SeasonMatchOut[]> {
  const response = await api.post(
    `/seasons/${seasonId}/schedule/generate/`,
    body,
  );
  return SeasonMatchListSchema.parse(response.data);
}

export async function getSeasonSettings(
  leagueId: number,
  signal?: AbortSignal,
): Promise<SeasonSettingsOut> {
  const response = await api.get(`/leagues/${leagueId}/seasons/settings/`, {
    signal,
  });
  return SeasonSettingsOutSchema.parse(response.data);
}

export async function updateSeasonSettings(
  leagueId: number,
  body: SeasonSettingsBody,
): Promise<SeasonSettingsOut> {
  const response = await api.put(
    `/leagues/${leagueId}/seasons/settings/`,
    body,
  );
  return SeasonSettingsOutSchema.parse(response.data);
}

export async function getSeasonTemplates(
  leagueId: number,
  signal?: AbortSignal,
): Promise<SeasonTemplateOut[]> {
  const response = await api.get(`/leagues/${leagueId}/seasons/templates/`, {
    signal,
  });
  return SeasonTemplateListOutSchema.parse(response.data).results;
}

export async function createSeasonTemplate(
  leagueId: number,
  body: SeasonTemplateWrite,
): Promise<SeasonTemplateOut> {
  const response = await api.post(
    `/leagues/${leagueId}/seasons/templates/`,
    body,
  );
  return SeasonTemplateOutSchema.parse(response.data);
}

export async function updateSeasonTemplate(
  leagueId: number,
  templateId: number,
  body: SeasonTemplateWrite,
): Promise<SeasonTemplateOut> {
  const response = await api.put(
    `/leagues/${leagueId}/seasons/templates/${templateId}/`,
    body,
  );
  return SeasonTemplateOutSchema.parse(response.data);
}

export async function deleteSeasonTemplate(
  leagueId: number,
  templateId: number,
): Promise<void> {
  await api.delete(`/leagues/${leagueId}/seasons/templates/${templateId}/`);
}

export async function saveSeasonAsTemplate(
  seasonId: number,
  body: SaveAsTemplate,
): Promise<SeasonTemplateOut> {
  const response = await api.post(
    `/seasons/${seasonId}/save-as-template/`,
    body,
  );
  return SeasonTemplateOutSchema.parse(response.data);
}

export async function getSeasonNotificationOptions(
  leagueId: number,
  signal?: AbortSignal,
): Promise<NotificationOptionsOut> {
  const response = await api.get(
    `/leagues/${leagueId}/seasons/notification-options/`,
    { signal },
  );
  return NotificationOptionsOutSchema.parse(response.data);
}

export async function getSeasonNotifications(
  seasonId: number,
  signal?: AbortSignal,
): Promise<SeasonNotificationsOut> {
  const response = await api.get(`/seasons/${seasonId}/notifications/`, {
    signal,
  });
  return SeasonNotificationsOutSchema.parse(response.data);
}

export async function updateSeasonNotifications(
  seasonId: number,
  body: NotificationConfig,
): Promise<NotificationConfig> {
  const response = await api.put(`/seasons/${seasonId}/notifications/`, body);
  return SeasonNotificationsOutSchema.parse(response.data).config;
}

const refreshParams = (refresh: boolean) =>
  refresh ? { refresh: true } : undefined;

/** Text and announcement channels of the league's organization. */
export async function getSeasonDiscordChannels(
  leagueId: number,
  refresh = false,
): Promise<DiscordChannel[]> {
  const response = await api.get(
    `/leagues/${leagueId}/seasons/discord/channels/`,
    { params: refreshParams(refresh) },
  );
  return discordChannelsResponseSchema.parse(response.data).channels;
}

/** Only roles that anyone may mention. */
export async function getSeasonDiscordRoles(
  leagueId: number,
  refresh = false,
): Promise<DiscordRole[]> {
  const response = await api.get(
    `/leagues/${leagueId}/seasons/discord/roles/`,
    { params: refreshParams(refresh) },
  );
  return discordRolesResponseSchema.parse(response.data).roles;
}

/** Null when the league has no organization to mute. */
export async function getMySeasonNotifications(
  seasonId: number,
  signal?: AbortSignal,
): Promise<MyNotificationsOut | null> {
  try {
    const response = await api.get(`/seasons/${seasonId}/my-notifications/`, {
      signal,
    });
    return MyNotificationsOutSchema.parse(response.data);
  } catch (error) {
    if (isAxiosError(error) && error.response?.status === 404) return null;
    throw error;
  }
}

export async function updateMySeasonNotifications(
  seasonId: number,
  body: MyNotificationsBody,
): Promise<MyNotificationsOut> {
  const response = await api.put(
    `/seasons/${seasonId}/my-notifications/`,
    body,
  );
  return MyNotificationsOutSchema.parse(response.data);
}
