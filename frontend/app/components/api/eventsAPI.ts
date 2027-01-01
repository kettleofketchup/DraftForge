import { isAxiosError } from 'axios';
import { z } from 'zod';
import type { HeroDraftConfigStatus } from '~/components/teamdraft/schemas';

import type {
  EligibilityReason,
  EventEligibility,
  EventListItem,
  EventResponse,
  EventSignupType,
  EventType,
  RollCallMode,
  SignupCloseMode,
  SignupOpenMode,
  SignupRefusal,
  StaffReasonPolicy,
  StartMentionScope,
} from '~/components/events/schemas';
import {
  discordEventStateSchema,
  eligibilityReasonSchema,
  eventEligibilitySchema,
  eventListItemSchema,
  eventResponseSchema,
  eventSignupSchema,
  signupRefusalSchema,
  signupResponseSchema,
  type DiscordEventState,
  type SignupResponse,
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

import {
  EventRosterSeatOutSchema,
  GrantSeatInSchema,
  HoldSeatInSchema,
  PlaceSignupInSchema,
  ReleaseSeatInSchema,
  RosterSeatViewSchema,
  type EventRosterSeatOut,
  type GrantSeatIn,
  type HoldSeatIn,
  type PlaceSignupIn,
  type ReleaseSeatIn,
} from '~/components/events/rosters.generated';

import { getLogger } from '~/lib/logger';

import type { RosterSettings } from '~/components/events/rosterConfig';
import axios from './axios';
import type { ReadyCheckSettings } from './eventRepeatersAPI';

const log = getLogger('eventsAPI');

export {
  createEventRepeater,
  createSeriesOneOffEvent,
  deleteEventRepeater,
  EventRepeaterListItemSchema,
  getEventRepeater,
  getEventRepeaters,
  getRepeaterSubscribers,
  reactivateRepeater,
  subscribeToRepeater,
  unsubscribeFromRepeater,
  updateEventRepeater,
} from './eventRepeatersAPI';
export type {
  EventRepeaterListItem,
  EventRepeaterType,
  RepeaterSubscriber,
  SeriesOneOffPayload,
} from './eventRepeatersAPI';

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

export type { SignupResponse };

export type SignupBody = {
  intent: 'rsvp' | 'tentative';
  profile?: Record<string, unknown>;
  /** Another member's user id; the backend checks every rule against them. */
  on_behalf_of?: number;
};

/** 400 body from POST /events/<id>/signup/. */
export type SignupErrorBody = SignupRefusal;

/** A signup the backend refused for eligibility reasons, with how to fix each. */
export class SignupAdmissionError extends Error {
  readonly reasons: EligibilityReason[];
  /** Kept so extractApiError still reads the refusal message. */
  readonly response: { status: number; data: SignupRefusal };

  constructor(refusal: SignupRefusal, status: number) {
    super(refusal.error);
    this.name = 'SignupAdmissionError';
    this.reasons = refusal.reasons;
    this.response = { status, data: refusal };
  }
}

function hasReasons(data: unknown): boolean {
  return (
    typeof data === 'object' &&
    data !== null &&
    'reasons' in data &&
    (!Array.isArray(data.reasons) || data.reasons.length > 0)
  );
}

function parseContract<T>(
  schema: z.ZodType<T>,
  data: unknown,
  what: string,
): T {
  const parsed = schema.safeParse(data);
  if (!parsed.success) {
    log.error(`Signup ${what} broke the API contract`, parsed.error);
    throw parsed.error;
  }
  return parsed.data;
}

/** GET /events/<id>/eligibility/?intent=… */
export type EligibilityIntent = 'main' | 'maybe';
export type EventEligibilityResponse = EventEligibility;

export async function getEventEligibility(
  eventId: number,
  intent: EligibilityIntent = 'main',
): Promise<EventEligibilityResponse> {
  const { data } = await axios.get(`/events/${eventId}/eligibility/`, {
    params: { intent },
  });
  return parseContract(eventEligibilitySchema, data, 'eligibility');
}

export async function signupForEvent(
  eventId: number,
  body: SignupBody,
): Promise<SignupResponse> {
  let data: unknown;
  try {
    ({ data } = await axios.post(`/events/${eventId}/signup/`, body));
  } catch (err) {
    const response = isAxiosError(err) ? err.response : undefined;
    if (response?.status === 400 && hasReasons(response.data)) {
      const refusal = parseContract(
        signupRefusalSchema,
        response.data,
        'refusal',
      );
      throw new SignupAdmissionError(refusal, response.status);
    }
    throw err;
  }
  return parseContract(signupResponseSchema, data, 'response');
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
  opts?: { mmr?: number; reason?: string; acknowledged_codes?: string[] },
): Promise<EventSignupType> {
  const body = {
    ...(opts?.mmr != null ? { mmr: opts.mmr } : {}),
    ...reasonPayload(opts?.reason),
    ...acknowledgedPayload(opts?.acknowledged_codes),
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

const rosterSeatChangeSchema = z.object({
  seat: EventRosterSeatOutSchema,
  signup: eventSignupSchema.nullable(),
});
export type RosterSeatChange = z.infer<typeof rosterSeatChangeSchema>;

const staffRosterSeatsSchema = z.object({
  rosters: z.array(
    z.object({
      id: z.number(),
      key: z.string(),
      name: z.string(),
      capacity: z.number().nullable(),
      general_capacity: z.number().nullable(),
      open_seats: z.number().nullable(),
      seats: z.array(RosterSeatViewSchema),
      held: z.array(RosterSeatViewSchema),
    }),
  ),
});
export type StaffRosterSeats = z.infer<typeof staffRosterSeatsSchema>;

/** Staff roster view: every special seat, with who a held seat is kept for. */
export async function getStaffRosterSeats(
  eventId: number,
): Promise<StaffRosterSeats> {
  const { data } = await axios.get(`/events/${eventId}/rosters/`);
  return staffRosterSeatsSchema.parse(data);
}

export async function holdRosterSeat(
  eventId: number,
  rosterKey: string,
  body: { discord_id: string | null; note: string },
): Promise<EventRosterSeatOut> {
  const payload: HoldSeatIn = HoldSeatInSchema.parse(body);
  const { data } = await axios.post(
    `/events/${eventId}/rosters/${rosterKey}/seats/`,
    payload,
  );
  return EventRosterSeatOutSchema.parse(data);
}

export async function grantRosterSeat(
  seatId: number,
  body: GrantSeatIn,
): Promise<RosterSeatChange> {
  const { data } = await axios.post(
    `/events/roster-seats/${seatId}/grant/`,
    GrantSeatInSchema.parse(body),
  );
  return rosterSeatChangeSchema.parse(data);
}

/** `/place/` body; optional fields take the backend defaults when omitted. */
export type PlaceSignupBody = Pick<PlaceSignupIn, 'roster_key' | 'list'> &
  Partial<Omit<PlaceSignupIn, 'roster_key' | 'list'>>;

const placeSignupPayloadSchema = PlaceSignupInSchema.partial({
  seat_id: true,
  force_main: true,
  reason: true,
});

/** Staff place a signup on a roster's main list, fill list or a seat. */
export async function placeSignup(
  signupId: number,
  {
    roster_key,
    list,
    seat_id,
    force_main,
    reason,
    acknowledged_codes,
  }: PlaceSignupBody,
): Promise<EventSignupType> {
  const payload = placeSignupPayloadSchema.parse({
    roster_key,
    list,
    ...(seat_id != null ? { seat_id } : {}),
    ...(force_main !== undefined ? { force_main } : {}),
    ...reasonPayload(reason),
    ...acknowledgedPayload(acknowledged_codes),
  });
  const { data } = await axios.post(
    `/events/signups/${signupId}/place/`,
    payload,
  );
  return eventSignupSchema.parse(data);
}

export async function releaseRosterSeat(
  seatId: number,
  body: ReleaseSeatIn,
): Promise<RosterSeatChange> {
  const { data } = await axios.post(
    `/events/roster-seats/${seatId}/release/`,
    ReleaseSeatInSchema.parse(body),
  );
  return rosterSeatChangeSchema.parse(data);
}

export async function cancelRosterSeatHold(seatId: number): Promise<void> {
  await axios.delete(`/events/roster-seats/${seatId}/`);
}

/** Staff re-evaluate a held signup's reasons; the status is not re-decided. */
export async function recheckSignup(
  signupId: number,
): Promise<EventSignupType> {
  const { data } = await axios.post(`/events/signups/${signupId}/recheck/`);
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

// backend/events/signups/transfer.py _member_safe_reasons: the eligibility reason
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

// backend/events/views EventViewSet.gate_metrics
export const gateMetricSchema = z.object({
  key: z.string(),
  label: z.string(),
  default_unit: z.string(),
});
export type GateMetric = z.infer<typeof gateMetricSchema>;

export async function getGateMetrics(): Promise<GateMetric[]> {
  const { data } = await axios.get('/events/gate-metrics/');
  return z.array(gateMetricSchema).parse(data);
}

// --- OrgEventDefaults ---

export interface OrgEventDefaultsType
  extends ReadyCheckSettings, RosterSettings {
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
  hero_draft_config?: unknown;
  hero_draft_config_status?: HeroDraftConfigStatus;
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
  parent_id: z.string().nullish(),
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
  permissions: z.string().optional(),
  above_bot: z.boolean().optional(),
});
export type DiscordRole = z.infer<typeof discordRoleSchema>;
const discordRolesResponseSchema = z.object({
  roles: z.array(discordRoleSchema),
});

export async function adminAddSignup(
  eventId: number,
  userId: number,
  reason?: string,
  acknowledgedCodes?: string[],
): Promise<EventSignupType> {
  const { data } = await axios.post(`/events/${eventId}/admin-signup/`, {
    user_id: userId,
    ...reasonPayload(reason),
    ...acknowledgedPayload(acknowledgedCodes),
  });
  return eventSignupSchema.parse(data);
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
  kind: 'text' | 'voice' | 'category' = 'text',
): Promise<DiscordChannel[]> {
  const params = new URLSearchParams();
  if (refresh) params.set('refresh', 'true');
  if (kind !== 'text') params.set('kind', kind);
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
