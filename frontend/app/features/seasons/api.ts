import api from '~/components/api/axios';
import {
  SeasonDetailSchema,
  SeasonListOutSchema,
  SeasonMatchListSchema,
  SeasonTeamListSchema,
  StandingsOutSchema,
  type SeasonDetail,
  type SeasonListOut,
  type SeasonMatchFilters,
  type SeasonMatchOut,
  type SeasonTeamOut,
  type StandingsOut,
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
