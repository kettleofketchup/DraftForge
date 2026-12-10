import api from '~/components/api/axios';
import {
  JobAcceptedSchema,
  JobStatusSchema,
  TeamChannelsResponseSchema,
  TournamentChannelAccessSchema,
  type CreateTeamChannelsRequest,
  type JobAccepted,
  type JobStatus,
  type MoveRequest,
  type TeamChannelScope,
  type TeamChannelsResponse,
  type TournamentChannelAccess,
} from './schemas';

const scopeBase = ({ kind, id }: TeamChannelScope) =>
  `/discord/${kind === 'tournament' ? 'tournaments' : 'events'}/${id}/discord-channels`;

export async function getTeamChannels(
  scope: TeamChannelScope,
): Promise<TeamChannelsResponse> {
  const { data } = await api.get(`${scopeBase(scope)}/`);
  return TeamChannelsResponseSchema.parse(data);
}

export async function createTeamChannels(
  scope: TeamChannelScope,
  body: CreateTeamChannelsRequest,
): Promise<JobAccepted> {
  const { data } = await api.post(`${scopeBase(scope)}/`, body);
  return JobAcceptedSchema.parse(data);
}

export async function removeTeamChannels(
  scope: TeamChannelScope,
): Promise<JobAccepted> {
  const { data } = await api.delete(`${scopeBase(scope)}/`);
  return JobAcceptedSchema.parse(data);
}

export async function moveTeamPlayers(
  scope: TeamChannelScope,
  direction: MoveRequest['direction'],
): Promise<JobAccepted> {
  const body: MoveRequest = { direction };
  const { data } = await api.post(`${scopeBase(scope)}/move/`, body);
  return JobAcceptedSchema.parse(data);
}

export async function getDiscordJob(jobId: string): Promise<JobStatus> {
  const { data } = await api.get(`/discord/discord-jobs/${jobId}/`);
  return JobStatusSchema.parse(data);
}

export async function getTournamentChannelAccess(
  tournamentId: number,
): Promise<TournamentChannelAccess> {
  const { data } = await api.get(`/tournaments/${tournamentId}/viewer/`);
  return TournamentChannelAccessSchema.parse(data);
}
