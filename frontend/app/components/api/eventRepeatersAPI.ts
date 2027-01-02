import { z } from 'zod';
import type { HeroDraftConfigStatus } from '~/components/teamdraft/schemas';

import type {
  CreateSeriesEventInput,
  EventStaffUser,
  EventType,
  ReadyCheckFields,
  RollCallMode,
  SignupCloseMode,
  SignupOpenMode,
  StaffReasonPolicy,
  StartMentionScope,
} from '~/components/events/schemas';

import type { RosterSettings } from '~/components/events/rosterConfig';
import axios from './axios';
import type { EventStaffPayload } from './eventsAPI';

// --- EventRepeater ---

export type ReadyCheckSettings = Omit<
  ReadyCheckFields,
  'roll_call_enabled' | 'roll_call_mode' | 'auto_confirm'
>;

export interface EventRepeaterType extends ReadyCheckSettings, RosterSettings {
  id: number;
  organization: number;
  organization_name: string;
  name: string;
  description: string;
  frequency: string;
  day_of_week: number | null;
  time_of_day: string;
  starts_at: string;
  ends_at: string | null;
  generate_days_ahead: number;
  is_active: boolean;
  created_by: number | null;
  host: EventStaffUser | null;
  helpers: EventStaffUser[];
  user_can_manage_event_staff: boolean;
  created_at: string;
  updated_at: string;
  tournament_name: string;
  tournament_league: number | null;
  tournament_type: string;
  game_type: number;
  draft_type: string;
  game_mode: string;
  custom_game_name: string;
  captains_draft_time: number;
  lobby_steam_league_id: number | null;
  people_per_team: number;
  number_of_teams: number | null;
  tournament_date: string | null;
  timezone: string;
  min_players: number | null;
  max_players: number | null;
  signup_deadline_hours: number | null;
  allow_team_signups: boolean;
  allow_user_signups: boolean;
  allow_on_behalf_signups?: boolean;
  line_withdraw_forfeits: boolean;
  line_switch_restamps: boolean;
  staff_reason_policy: StaffReasonPolicy;
  allow_spot_transfer: boolean;
  auto_approve: boolean;
  auto_confirm: boolean;
  require_mmr_verified: boolean;
  require_steam_id: boolean;
  require_profile_complete: boolean;
  require_steam_id_for_steam_games?: boolean;
  require_steam_id_when_skill_gated?: boolean;
  require_validated_proof?: boolean;
  proof_max_age_days?: number;
  roll_call_enabled: boolean;
  roll_call_mode: RollCallMode;
  signup_open_mode: SignupOpenMode;
  signups_open_hours_before: number;
  staff_signup_lead_minutes: number | null;
  contributor_signup_lead_minutes: number | null;
  contributor_min_points: number;
  signup_close_mode: SignupCloseMode;
  allow_active_mmr: boolean;
  allow_previous_rank: boolean;
  allow_battlecup_rating: boolean;
  discord_create_event: boolean;
  discord_sync_signups: boolean;
  discord_event_title: string;
  discord_event_description: string;
  discord_event_info: string;
  discord_signup_reminder: boolean;
  discord_signup_reminder_hours: number;
  discord_confirm_attendance: boolean;
  discord_profile_reminder: boolean;
  discord_mark_interested: boolean;
  discord_post_signups: boolean;
  discord_post_signups_channel_id: string;
  discord_announcement: boolean;
  discord_announcement_channel_id: string;
  discord_announcement_hours: number;
  discord_confirm_attendance_channel_id: string;
  discord_profile_reminder_channel_id: string;
  discord_new_event_channel_id: string;
  discord_subscriber_dm?: boolean;
  discord_subscriber_dm_hours?: number;
  discord_require_rank_screenshot: boolean;
  discord_require_battlecup_screenshot: boolean;
  min_mmr: number | null;
  discord_notify_new_events: boolean;
  discord_profile_reminder_hours: number;
  discord_confirm_attendance_hours: number;
  discord_announcement_role_ids: string[];
  discord_signup_role_ids: string[];
  discord_start_mention: boolean;
  discord_start_mention_minutes: number;
  discord_start_mention_scope: StartMentionScope;
  auto_create_hero_drafts: boolean;
  discord_send_draft_link: boolean;
  discord_send_herodraft_link: boolean;
  dota_lobby_mode?: 'off' | 'manual' | 'auto';
  dota_lobby_launch?: 'manual' | 'auto';
  dota_lobby_region?: string;
  discord_send_lobby_info?: boolean;
  dota_lobby_password_mode?: 'random' | 'fixed';
  /** Write-only: never in responses (staff read it from lobby-password/). */
  dota_lobby_password?: string;
  draft_timer_enabled?: boolean;
  draft_grace_time_ms?: number;
  draft_reserve_time_ms?: number;
  draft_timeout_action?: string;
  hero_timer_enabled?: boolean;
  hero_grace_time_ms?: number;
  hero_reserve_time_ms?: number;
  hero_draft_config?: unknown;
  hero_draft_config_status?: HeroDraftConfigStatus;
  subscriber_count: number;
  is_subscribed: boolean;
  next_event_date: string | null;
}

// backend/events/serializers.py EventRepeaterSlimSerializer
export const EventRepeaterListItemSchema = z.object({
  id: z.number(),
  organization: z.number(),
  organization_name: z.string(),
  name: z.string(),
  frequency: z.string(),
  day_of_week: z.number().nullable(),
  time_of_day: z.string(),
  timezone: z.string(),
  is_active: z.boolean(),
  discord_notify_new_events: z.boolean(),
  subscriber_count: z.number(),
  is_subscribed: z.boolean(),
  next_event_date: z.string().nullable(),
});
export type EventRepeaterListItem = z.infer<typeof EventRepeaterListItemSchema>;

export async function getEventRepeaters(params?: {
  organization?: number;
}): Promise<EventRepeaterListItem[]> {
  const response = await axios.get('/events/repeaters/', {
    params: params?.organization ? { organization: params.organization } : {},
  });
  return z.array(EventRepeaterListItemSchema).parse(response.data);
}

export async function createEventRepeater(
  payload: Partial<EventRepeaterType>,
): Promise<EventRepeaterType> {
  const { data } = await axios.post<EventRepeaterType>(
    '/events/repeaters/',
    payload,
  );
  return data;
}

export async function getEventRepeater(id: number): Promise<EventRepeaterType> {
  const { data } = await axios.get<EventRepeaterType>(
    `/events/repeaters/${id}/`,
  );
  return data;
}

export async function updateEventRepeater(
  repeaterId: number,
  payload: Partial<EventRepeaterType>,
): Promise<EventRepeaterType> {
  const { data } = await axios.patch<EventRepeaterType>(
    `/events/repeaters/${repeaterId}/`,
    payload,
  );
  return data;
}

export async function setRepeaterStaff(
  repeaterId: number,
  payload: EventStaffPayload,
): Promise<EventRepeaterType> {
  const { data } = await axios.put<EventRepeaterType>(
    `/events/repeaters/${repeaterId}/staff/`,
    payload,
  );
  return data;
}

/** A one-off event body. A random lobby password mode sends no password. */
export type SeriesOneOffPayload = Omit<
  CreateSeriesEventInput,
  | 'dota_lobby_password_mode'
  | 'dota_lobby_password'
  | 'dota_lobby_password_saved'
> & {
  dota_lobby_password_mode?: 'random' | 'fixed';
  dota_lobby_password?: string;
  open_signups?: boolean;
};

export async function createSeriesOneOffEvent(
  repeaterId: number,
  payload: SeriesOneOffPayload,
): Promise<EventType> {
  const { data } = await axios.post<EventType>(
    `/events/repeaters/${repeaterId}/create-event/`,
    payload,
  );
  return data;
}

export async function deleteEventRepeater(repeaterId: number): Promise<void> {
  await axios.delete(`/events/repeaters/${repeaterId}/`);
}

export async function reactivateRepeater(
  repeaterId: number,
): Promise<{ detail: string; created_count: number; is_active: boolean }> {
  const { data } = await axios.post(
    `/events/repeaters/${repeaterId}/reactivate/`,
  );
  return data;
}

export async function subscribeToRepeater(repeaterId: number): Promise<void> {
  await axios.post(`/events/repeaters/${repeaterId}/subscribe/`);
}

export async function unsubscribeFromRepeater(
  repeaterId: number,
): Promise<void> {
  await axios.post(`/events/repeaters/${repeaterId}/unsubscribe/`);
}

export interface RepeaterSubscriber {
  id: number;
  username: string;
  nickname: string | null;
  discordNickname: string | null;
  discordId: string | null;
  avatar: string | null;
  created_at: string;
}

export async function getRepeaterSubscribers(
  repeaterId: number,
): Promise<RepeaterSubscriber[]> {
  const { data } = await axios.get<RepeaterSubscriber[]>(
    `/events/repeaters/${repeaterId}/subscribers/`,
  );
  return data;
}
