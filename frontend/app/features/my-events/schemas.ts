import { z } from 'zod';
import { EventState } from '~/components/events/schemas';

// Mirrors ManagedEventSerializer in backend/events/serializers/events.py.
export const ManagedEventSchema = z.object({
  id: z.number(),
  organization: z.number(),
  organization_name: z.string(),
  name: z.string(),
  state: z.enum([
    EventState.UPCOMING,
    EventState.SIGNUPS_OPEN,
    EventState.ROLL_CALL,
    EventState.IN_PROGRESS,
  ]),
  scheduled_at: z.string(),
  ends_at: z.string().nullable(),
  signups_open_at: z.string().nullable(),
  tournament: z.number().nullable(),
  signup_count: z.number(),
  confirmed_count: z.number(),
  pending_count: z.number(),
  is_overdue: z.boolean(),
  user_can_edit: z.boolean(),
  user_can_manage_event_staff: z.boolean(),
  completion_awards_points: z.boolean(),
});

// Mirrors managed_events_payload in backend/events/managed.py.
export const ManagedEventsSchema = z.object({
  viewer_pk: z.number(),
  has_role: z.boolean(),
  events: z.array(ManagedEventSchema),
  has_more: z.boolean(),
  list_organization: z.number().nullable(),
  create_organizations: z.array(z.object({ id: z.number(), name: z.string() })),
});

export type ManagedEvent = z.infer<typeof ManagedEventSchema>;
export type ManagedEvents = z.infer<typeof ManagedEventsSchema>;
