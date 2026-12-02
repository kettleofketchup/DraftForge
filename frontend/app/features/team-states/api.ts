import { isAxiosError } from 'axios';
import api from '~/components/api/axios';
import { TeamStateSchema, type TeamState } from './schemas';

/** A recorded team state, or null when it is missing or not readable by the viewer. */
export async function getTeamState(stateId: string): Promise<TeamState | null> {
  try {
    const response = await api.get(`/team-states/${stateId}/`);
    return TeamStateSchema.parse(response.data);
  } catch (error) {
    if (isAxiosError(error) && error.response?.status === 404) return null;
    throw error;
  }
}
