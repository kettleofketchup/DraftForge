import { isAxiosError } from 'axios';
import { z } from 'zod';

import type {
  CreateSeriesEventInput,
  EligibilityReason,
  EventEligibility,
  EventListItem,
  EventResponse,
  EventSignupType,
  EventType,
  ReadyCheckFields,
  RollCallMode,
  SignupOpenMode,
  StaffReasonPolicy,
  StartMentionScope,
} from '~/components/events/schemas';
import {
  discordEventStateSchema,
  eligibilityReasonSchema,
  eventListItemSchema,
  eventResponseSchema,
  eventSignupSchema,
  type DiscordEventState,
} from '~/components/events/schemas';
import {
  signupHistoryPageSchema,
  type SignupHistoryPage,
} from '~/components/events/signupHistorySchemas';
import {
  signupRecordsResponseSchema,
  type SignupRecordsFilters,
  type SignupRecordsResponse,
} from '~/components/events/signupRecordsSchemas';

import axios from './axios';

export async function getEvents(params?: {
  organization?: number;
  state?: string;
  states?: string[];
  search?: string;
  ordering?: string;
  event_repeater?: number;
}): Promise<EventListItem[]> {
  const sp = new URLSearchParams();
  if (params?.organization) sp.set('organization', String(params.organization));
  if (params?.state) sp.set('state', params.state);
  if (params?.states?.length) sp.set('states', params.states.join(','));
  if (params?.search) sp.set('search', params.search);
  if (params?.ordering) sp.set('ordering', params.ordering);
  if (params?.event_repeater)
    sp.set('event_repeater', String(params.event_repeater));
  const q = sp.toString();
  const { data } = await axios.get(`/events/${q ? `?${q}` : ''}`);
  return z.array(eventListItemSchema).parse(data);
}

export async function getEvent(eventId: number): Promise<EventResponse> {
  const { data } = await axios.get(`/events/${eventId}/`);
  return eventResponseSchema.parse(data);
}

/** An event create/update body: the readable fields plus the write-only password. */
export type EventWritePayload = Partial<EventType> & {
  dota_lobby_password?: string;
};

export async function createEvent(
  payload: EventWritePayload,
  openSignups = false,
): Promise<EventType> {
  const params = openSignups ? '?open_signups=true' : '';
  const { data } = await axios.post<EventType>(`/events/${params}`, payload);
  return data;
}

export async function updateEvent(
  eventId: number,
  payload: EventWritePayload,
): Promise<EventType> {
  const { data } = await axios.patch<EventType>(`/events/${eventId}/`, payload);
  return data;
}

export type DeleteEventOptions = { confirm?: boolean };

const signupRecordsConflictSchema = z.object({
  error: z.literal('has_signup_records'),
  count: z.number().int().nonnegative(),
});

/** DELETE refused because the event has signup ledger entries. */
export class EventSignupRecordsConflict extends Error {
  readonly count: number;

  constructor(count: number) {
    super('Event has signup records');
    this.name = 'EventSignupRecordsConflict';
    this.count = count;
  }
}

export async function deleteEvent(
  eventId: number,
  options?: DeleteEventOptions,
): Promise<void> {
  try {
    if (options?.confirm === true) {
      await axios.delete(`/events/${eventId}/`, {
        params: { confirm: 'true' },
      });
    } else {
      await axios.delete(`/events/${eventId}/`);
    }
  } catch (err) {
    if (isAxiosError(err) && err.response?.status === 409) {
      const conflict = signupRecordsConflictSchema.safeParse(err.response.data);
      if (conflict.success) {
        throw new EventSignupRecordsConflict(conflict.data.count);
      }
    }
    throw err;
  }
}

export type SignupBody = {
  intent: 'rsvp' | 'tentative';
  profile?: Record<string, unknown>;
};

/** 400 body from POST /events/<id>/signup/. */
export type SignupErrorBody = {
  error: string;
  reasons: EligibilityReason[];
};

/** GET /events/<id>/eligibility/?intent=… */
export type EligibilityIntent = 'main' | 'maybe';
export type EventEligibilityResponse = EventEligibility;

export async function signupForEvent(
  eventId: number,
  body: SignupBody,
): Promise<EventSignupType> {
  const { data } = await axios.post<EventSignupType>(
    `/events/${eventId}/signup/`,
    body,
  );
  return data;
}

export async function openSignups(eventId: number): Promise<EventType> {
  const { data } = await axios.post<EventType>(
    `/events/${eventId}/open_signups/`,
  );
  return data;
}

export async function startRollCall(eventId: number): Promise<EventType> {
  const { data } = await axios.post<EventType>(
    `/events/${eventId}/start_roll_call/`,
  );
  return data;
}

export async function reopenSignups(eventId: number): Promise<EventType> {
  const { data } = await axios.post<EventType>(
    `/events/${eventId}/reopen_signups/`,
  );
  return data;
}

export async function startTournament(eventId: number): Promise<EventType> {
  const { data } = await axios.post<EventType>(
    `/events/${eventId}/start_tournament/`,
  );
  return data;
}

export type CancelEventOptions = { reason?: string };

export async function cancelEvent(
  eventId: number,
  options?: CancelEventOptions,
): Promise<EventType> {
  const body = options?.reason === undefined ? {} : { reason: options.reason };
  const { data } = await axios.post(`/events/${eventId}/cancel/`, body);
  return eventResponseSchema.parse(data);
}

export async function completeEvent(eventId: number): Promise<EventType> {
  const { data } = await axios.post<EventType>(`/events/${eventId}/complete/`);
  return data;
}

export interface EventStaffPayload {
  host_id: number | null;
  helper_ids: number[];
}

export async function setEventStaff(
  eventId: number,
  payload: EventStaffPayload,
): Promise<EventType> {
  const { data } = await axios.put<EventType>(
    `/events/${eventId}/staff/`,
    payload,
  );
  return data;
}

export async function restartTournament(eventId: number): Promise<EventType> {
  const { data } = await axios.post<EventType>(
    `/events/${eventId}/restart_tournament/`,
  );
  return data;
}

export async function getEventSignups(
  eventId: number,
): Promise<EventSignupType[]> {
  const { data } = await axios.get<EventSignupType[]>(
    `/events/signups/?event=${eventId}`,
  );
  return data;
}

export interface VoidWithdrawalBody {
  reason?: string;
  acknowledged_codes?: string[];
}

function reasonPayload(reason?: string): { reason: string } | undefined {
  const trimmed = reason?.trim();
  return trimmed ? { reason: trimmed } : undefined;
}

export async function approveSignup(
  signupId: number,
  opts?: { mmr?: number; reason?: string },
): Promise<EventSignupType> {
  const body = {
    ...(opts?.mmr != null ? { mmr: opts.mmr } : {}),
    ...reasonPayload(opts?.reason),
  };
  const { data } = await axios.post(
    `/events/signups/${signupId}/approve/`,
    Object.keys(body).length ? body : undefined,
  );
  return eventSignupSchema.parse(data);
}

export async function rejectSignup(
  signupId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/reject/`,
    reasonPayload(reason),
  );
  return eventSignupSchema.parse(data);
}

export async function confirmSignup(
  signupId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/confirm/`,
    reasonPayload(reason),
  );
  return eventSignupSchema.parse(data);
}

export async function cancelSignup(
  signupId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/cancel_signup/`,
    reasonPayload(reason),
  );
  return eventSignupSchema.parse(data);
}

export async function unconfirmSignup(
  signupId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/unconfirm/`,
    reasonPayload(reason),
  );
  return eventSignupSchema.parse(data);
}

export async function demoteSignup(
  signupId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/demote/`,
    reasonPayload(reason),
  );
  return eventSignupSchema.parse(data);
}

function acknowledgedPayload(
  codes: string[] = [],
): { acknowledged_codes: string[] } | undefined {
  return codes.length ? { acknowledged_codes: codes } : undefined;
}

export async function reinstateSignup(
  signupId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/reinstate/`,
    reasonPayload(reason),
  );
  return eventSignupSchema.parse(data);
}

export async function voidWithdrawal(
  signupId: number,
  { reason, acknowledged_codes }: VoidWithdrawalBody = {},
): Promise<EventSignupType> {
  const { data } = await axios.post(
    `/events/signups/${signupId}/void-withdrawal/`,
    { ...reasonPayload(reason), ...acknowledgedPayload(acknowledged_codes) },
  );
  return eventSignupSchema.parse(data);
}

export const spotTransferResponseSchema = z.object({
  mode: z.enum(['transfer', 'swap']),
  correlation_id: z.string(),
  giver: eventSignupSchema,
  recipient: eventSignupSchema,
});
export type SpotTransferResponse = z.infer<typeof spotTransferResponseSchema>;

export interface SpotTransferBody {
  recipient_user_id: number;
  reason?: string;
  acknowledged_codes?: string[];
}

export async function transferSpot(
  signupId: number,
  { recipient_user_id, reason, acknowledged_codes }: SpotTransferBody,
): Promise<SpotTransferResponse> {
  const { data } = await axios.post(`/events/signups/${signupId}/transfer/`, {
    recipient_user_id,
    ...reasonPayload(reason),
    ...acknowledgedPayload(acknowledged_codes),
  });
  return spotTransferResponseSchema.parse(data);
}

// backend/events/services.py _member_safe_reasons: the eligibility reason
// shape, with the recipient's own profile params redacted.
export const spotTransferReasonSchema = eligibilityReasonSchema;
export type SpotTransferReason = z.infer<typeof spotTransferReasonSchema>;

const spotTransferRefusalSchema = z.object({
  code: z.string(),
  error: z.string(),
  reasons: z.array(spotTransferReasonSchema).default([]),
});
export type SpotTransferRefusal = z.infer<typeof spotTransferRefusalSchema>;

export function getSpotTransferRefusal(
  err: unknown,
): SpotTransferRefusal | null {
  if (!isAxiosError(err) || err.response?.status !== 400) return null;
  const parsed = spotTransferRefusalSchema.safeParse(err.response.data);
  return parsed.success ? parsed.data : null;
}

// --- EventRepeater ---

type ReadyCheckSettings = Omit<
  ReadyCheckFields,
  'roll_call_enabled' | 'roll_call_mode' | 'auto_confirm'
>;

export interface EventRepeaterType extends ReadyCheckSettings {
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
  line_withdraw_forfeits: boolean;
  line_switch_restamps: boolean;
  staff_reason_policy: StaffReasonPolicy;
  allow_spot_transfer: boolean;
  auto_approve: boolean;
  auto_confirm: boolean;
  require_mmr_verified: boolean;
  require_steam_id: boolean;
  require_profile_complete: boolean;
  roll_call_enabled: boolean;
  roll_call_mode: RollCallMode;
  signup_open_mode: SignupOpenMode;
  signups_open_hours_before: number;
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

// --- OrgEventDefaults ---

export interface OrgEventDefaultsType extends ReadyCheckSettings {
  id: number;
  organization: number;
  tournament_name: string;
  tournament_league: number | null;
  tournament_type: string;
  game_type: number;
  draft_type: string;
  draft_timer_enabled?: boolean;
  draft_grace_time_ms?: number;
  draft_reserve_time_ms?: number;
  draft_timeout_action?: string;
  hero_timer_enabled?: boolean;
  hero_grace_time_ms?: number;
  hero_reserve_time_ms?: number;
  people_per_team: number;
  number_of_teams: number | null;
  tournament_date: string | null;
  game_mode: string;
  custom_game_name: string;
  captains_draft_time: number;
  lobby_steam_league_id: number | null;
  timezone: string;
  min_players: number | null;
  max_players: number | null;
  signup_deadline_hours: number | null;
  allow_team_signups: boolean;
  allow_user_signups: boolean;
  line_withdraw_forfeits: boolean;
  line_switch_restamps: boolean;
  staff_reason_policy: StaffReasonPolicy;
  allow_spot_transfer: boolean;
  auto_approve: boolean;
  auto_confirm: boolean;
  require_mmr_verified: boolean;
  require_steam_id: boolean;
  require_profile_complete: boolean;
  roll_call_enabled: boolean;
  roll_call_mode: RollCallMode;
  signup_open_mode: SignupOpenMode;
  signups_open_hours_before: number;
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
  discord_confirm_attendance_hours: number;
  discord_profile_reminder: boolean;
  discord_profile_reminder_hours: number;
  discord_mark_interested: boolean;
  discord_post_signups: boolean;
  discord_post_signups_channel_id: string;
  discord_announcement: boolean;
  discord_announcement_channel_id: string;
  discord_announcement_hours: number;
  discord_confirm_attendance_channel_id: string;
  discord_profile_reminder_channel_id: string;
  discord_new_event_channel_id: string;
  discord_announcement_role_ids: string[];
  discord_signup_role_ids: string[];
  discord_start_mention: boolean;
  discord_start_mention_minutes: number;
  discord_start_mention_scope: StartMentionScope;
  discord_subscriber_dm?: boolean;
  discord_subscriber_dm_hours?: number;
  discord_require_rank_screenshot: boolean;
  discord_require_battlecup_screenshot: boolean;
  min_mmr: number | null;
}

export async function getOrgEventDefaults(
  orgId: number,
): Promise<OrgEventDefaultsType> {
  const { data } = await axios.get<OrgEventDefaultsType>(
    `/events/defaults/?organization=${orgId}`,
  );
  return data;
}

export async function updateOrgEventDefaults(
  defaultsId: number,
  payload: Partial<OrgEventDefaultsType>,
): Promise<OrgEventDefaultsType> {
  const { data } = await axios.patch<OrgEventDefaultsType>(
    `/events/defaults/${defaultsId}/`,
    payload,
  );
  return data;
}

// backend/discordbot/services/channels.py _fetch_guild_channels
export const discordChannelSchema = z.object({
  id: z.string(),
  name: z.string(),
  type: z.number().int(),
  type_label: z.string(),
});
export type DiscordChannel = z.infer<typeof discordChannelSchema>;
const discordChannelsResponseSchema = z.object({
  channels: z.array(discordChannelSchema),
});

// backend/discordbot/services/roles.py _fetch_guild_roles
export const discordRoleSchema = z.object({
  id: z.string(),
  name: z.string(),
  color: z.number().int(),
  mentionable: z.boolean(),
  position: z.number().int(),
});
export type DiscordRole = z.infer<typeof discordRoleSchema>;
const discordRolesResponseSchema = z.object({
  roles: z.array(discordRoleSchema),
});

export async function adminAddSignup(
  eventId: number,
  userId: number,
  reason?: string,
): Promise<EventSignupType> {
  const { data } = await axios.post(`/events/${eventId}/admin-signup/`, {
    user_id: userId,
    ...reasonPayload(reason),
  });
  return eventSignupSchema.parse(data);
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

export async function getEventDiscordState(
  eventId: number,
): Promise<DiscordEventState | null> {
  try {
    const { data } = await axios.get(`/events/${eventId}/discord/`);
    return discordEventStateSchema.parse(data);
  } catch (error) {
    if (isAxiosError(error) && error.response?.status === 404) return null;
    throw error;
  }
}

export async function getDiscordChannels(
  orgId: number,
  refresh = false,
  kind: 'text' | 'voice' = 'text',
): Promise<DiscordChannel[]> {
  const params = new URLSearchParams();
  if (refresh) params.set('refresh', 'true');
  if (kind === 'voice') params.set('kind', kind);
  const query = params.toString();
  const { data } = await axios.get(
    `/discord/organizations/${orgId}/channels/${query ? `?${query}` : ''}`,
  );
  return discordChannelsResponseSchema.parse(data).channels;
}

export async function getDiscordRoles(
  orgId: number,
  refresh = false,
): Promise<DiscordRole[]> {
  const params = refresh ? '?refresh=true' : '';
  const { data } = await axios.get(
    `/discord/organizations/${orgId}/roles/${params}`,
  );
  return discordRolesResponseSchema.parse(data).roles;
}

export async function getEventSignupHistory(
  eventId: number,
  params: { user?: number; action?: string; cursor?: string },
): Promise<SignupHistoryPage> {
  const { data } = await axios.get(`/events/${eventId}/signup-history/`, {
    params: {
      ...(params.user !== undefined && { user: params.user }),
      ...(params.action !== undefined && { action: params.action }),
      ...(params.cursor !== undefined && { cursor: params.cursor }),
    },
  });
  return signupHistoryPageSchema.parse(data);
}

function signupRecordsParams(
  filters: SignupRecordsFilters,
): Record<string, string | number> {
  return Object.fromEntries(
    Object.entries(filters).filter(([, value]) => value !== undefined),
  ) as Record<string, string | number>;
}

export async function getSignupRecords(
  orgId: number,
  filters: SignupRecordsFilters,
): Promise<SignupRecordsResponse> {
  const { data } = await axios.get(`/organizations/${orgId}/signup-records/`, {
    params: signupRecordsParams(filters),
  });
  return signupRecordsResponseSchema.parse(data);
}

const FILENAME_STAR_RE = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i;
const FILENAME_RE = /filename\s*=\s*"?([^";]+)"?/i;

export function filenameFromDisposition(
  header: unknown,
  fallback: string,
): string {
  if (typeof header !== 'string') return fallback;
  const star = FILENAME_STAR_RE.exec(header)?.[1]?.trim();
  if (star) {
    try {
      return decodeURIComponent(star.replace(/^"|"$/g, ''));
    } catch {
      // fall through to the plain filename
    }
  }
  return FILENAME_RE.exec(header)?.[1]?.trim() || fallback;
}

export async function downloadSignupRecordsCsv(
  orgId: number,
  filters: { since: string; until: string },
): Promise<{ blob: Blob; filename: string }> {
  try {
    const response = await axios.get(
      `/organizations/${orgId}/signup-records/`,
      {
        params: { ...filters, format: 'csv' },
        responseType: 'blob',
      },
    );
    return {
      blob: response.data as Blob,
      filename: filenameFromDisposition(
        response.headers?.['content-disposition'],
        `signup-records-${orgId}.csv`,
      ),
    };
  } catch (err) {
    const response = isAxiosError(err) ? err.response : undefined;
    if (response && response.data instanceof Blob) {
      try {
        response.data = JSON.parse(await response.data.text());
      } catch {
        // not JSON: keep the raw body
      }
    }
    throw err;
  }
}

export function signupRecordsErrorCode(err: unknown): string | undefined {
  if (!isAxiosError(err)) return undefined;
  const data: unknown = err.response?.data;
  if (!data || typeof data !== 'object') return undefined;
  const code = (data as { code?: unknown }).code;
  return typeof code === 'string' ? code : undefined;
}
