import api from '~/components/api/axios';
import { ManagedEventsSchema, type ManagedEvents } from './schemas';

export async function getManagedEvents(): Promise<ManagedEvents> {
  const response = await api.get('/events/managed/');
  return ManagedEventsSchema.parse(response.data);
}
