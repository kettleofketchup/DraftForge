import { z } from 'zod';
import {
  type FixActionPayload,
  ReasonPayloadSchema,
  SignupRefusalPayloadSchema,
} from '~/components/events/eligibility.generated';
import {
  EventRosterOutSchema,
  RosterTemplateSchema,
} from '~/components/events/rosters.generated';
import { refineLobbyPassword } from '~/components/lobby/password';
import {
  DraftSettingsFormSchema,
  HeroDraftConfigStatusSchema,
  HeroDraftSelectionSchema,
} from '~/components/teamdraft/schemas';
import {
  MAYBE_PLACEMENTS,
  MULTI_ROSTER_FITS,
  PRE_CULL_PROMOTIONS,
  rosterConfigSchema,
} from './rosterConfig';

export const EventState = {
  UPCOMING: 'upcoming',
  SIGNUPS_OPEN: 'signups_open',
  ROLL_CALL: 'roll_call',
  IN_PROGRESS: 'in_progress',
  COMPLETED: 'completed',
  CANCELLED: 'cancelled',
} as const;

export const SignupStatus = {
  RSVP: 'rsvp',
  PENDING_APPROVAL: 'pending_approval',
  APPROVED: 'approved',
  CONFIRMED: 'confirmed',
  WAITLISTED: 'waitlisted',
  TENTATIVE: 'tentative',
  REJECTED: 'rejected',
  CANCELLED: 'cancelled',
  DROPPED: 'dropped',
} as const;

export const REMOVED_SIGNUP_STATUSES = [
  'cancelled',
  'rejected',
  'dropped',
] as const;

export const ROLL_CALL_MODES = ['manual', 'automatic'] as const;
export type RollCallMode = (typeof ROLL_CALL_MODES)[number];
export const ROLL_CALL_MODE_LABELS: Record<RollCallMode, string> = {
  manual: 'Staff-verified',
  automatic: 'Automatic',
};

export function rollCallLabel(enabled: boolean, mode: string): string {
  if (!enabled) return 'Disabled';
  return ROLL_CALL_MODE_LABELS[mode as RollCallMode] ?? mode;
}

export const START_MENTION_SCOPES = ['main', 'all_active'] as const;
export type StartMentionScope = (typeof START_MENTION_SCOPES)[number];

export const READY_CHECK_SCOPES = ['main_only', 'main_and_fill'] as const;
export type ReadyCheckScope = (typeof READY_CHECK_SCOPES)[number];
export const READY_CHECK_SCOPE_LABELS: Record<ReadyCheckScope, string> = {
  main_only: 'Main roster only',
  main_and_fill: 'Main roster and waitlist',
};

export const LOW_COMPLETION_ACTIONS = [
  'non_binding',
  'hold_for_staff',
  'drop_anyway',
] as const;
export type LowCompletionAction = (typeof LOW_COMPLETION_ACTIONS)[number];
export const LOW_COMPLETION_ACTION_LABELS: Record<LowCompletionAction, string> =
  {
    non_binding: 'Make the check non-binding (drop nobody)',
    hold_for_staff: 'Hold drops for staff, the host or helpers to decide',
    drop_anyway: 'Drop unconfirmed anyway',
  };

export const STAFF_REASON_POLICIES = [
  'optional',
  'placements',
  'all_staff_changes',
] as const;
export type StaffReasonPolicy = (typeof STAFF_REASON_POLICIES)[number];
export const STAFF_REASON_POLICY_LABELS: Record<StaffReasonPolicy, string> = {
  optional: 'Optional',
  placements: 'Required for placements',
  all_staff_changes: 'Required for every staff change',
};

export const POST_CULL_FILL_MODES = [
  'none',
  'line_order',
  'voice_arrival',
] as const;
export type PostCullFillMode = (typeof POST_CULL_FILL_MODES)[number];
export const POST_CULL_FILL_MODE_LABELS: Record<PostCullFillMode, string> = {
  none: 'Do not fill',
  line_order: 'Line order',
  voice_arrival: 'Order of arrival in the event call',
};

const DISCORD_ID_REGEX = /^(\d{17,20})?$/;

export const Commitment = {
  MAIN: 'main',
  MAYBE: 'maybe',
} as const;

export const GameMode = {
  NORMAL: 'normal',
  CAPTAINS_MODE: 'captains_mode',
  TURBO: 'turbo',
  CUSTOM: 'custom',
} as const;

export const eventStaffUserSchema = z.object({
  pk: z.number(),
  username: z.string(),
  nickname: z.string().nullable(),
  discordNickname: z.string().nullish(),
  guildNickname: z.string().nullish(),
  avatarUrl: z.string().nullable(),
});

export type EventStaffUser = z.infer<typeof eventStaffUserSchema>;

/** When an event opens signups; the backend derives signups_open_at from it. */
export const SIGNUP_OPEN_MODES = ['manual', 'immediate', 'scheduled'] as const;
export type SignupOpenMode = (typeof SIGNUP_OPEN_MODES)[number];

/** Mirrors MAX_SIGNUPS_OPEN_HOURS_BEFORE in backend/events/signup_schedule.py. */
export const MAX_SIGNUPS_OPEN_HOURS_BEFORE = 24 * 60;

export const signupOpenSchema = z.object({
  signup_open_mode: z.enum(SIGNUP_OPEN_MODES),
  signups_open_hours_before: z
    .number()
    .int({ error: 'Enter a whole number of days' })
    .min(0, { error: "Days can't be negative" })
    .max(MAX_SIGNUPS_OPEN_HOURS_BEFORE, {
      error: `Must be ${MAX_SIGNUPS_OPEN_HOURS_BEFORE / 24} days or fewer`,
    }),
});

export const SIGNUP_OPEN_DEFAULTS: z.input<typeof signupOpenSchema> = {
  signup_open_mode: 'manual',
  signups_open_hours_before: 72,
};

/** When self sign-ups close; mirrors SignupCloseMode in backend/events/constants.py. */
export const SIGNUP_CLOSE_MODES = ['roll_call', 'start', 'end'] as const;
export type SignupCloseMode = (typeof SIGNUP_CLOSE_MODES)[number];

/** Mirrors MAX_SIGNUP_LEAD_MINUTES in backend/events/constants.py. */
export const MAX_SIGNUP_LEAD_MINUTES = 30 * 24 * 60;
export const MAX_SIGNUP_DEADLINE_HOURS = MAX_SIGNUPS_OPEN_HOURS_BEFORE;

const leadMinutesSchema = z
  .number()
  .int({ error: 'Enter a whole number' })
  .min(0, { error: "Lead time can't be negative" })
  .max(MAX_SIGNUP_LEAD_MINUTES, {
    error: `Must be ${MAX_SIGNUP_LEAD_MINUTES / 60} hours (30 days) or fewer`,
  })
  .nullable();

export const signupWindowSchema = z.object({
  staff_signup_lead_minutes: leadMinutesSchema,
  contributor_signup_lead_minutes: leadMinutesSchema,
  contributor_min_points: z
    .number()
    .int({ error: 'Enter a whole number' })
    .min(1, { error: 'Must be at least 1 point' }),
  signup_close_mode: z.enum(SIGNUP_CLOSE_MODES),
  signup_deadline_hours: z
    .number()
    .int({ error: 'Enter a whole number of hours' })
    .min(0, { error: "Hours can't be negative" })
    .max(MAX_SIGNUP_DEADLINE_HOURS, {
      error: `Must be ${MAX_SIGNUP_DEADLINE_HOURS} hours or fewer`,
    })
    .nullable(),
});

export type SignupWindowFields = z.infer<typeof signupWindowSchema>;

export const SIGNUP_WINDOW_DEFAULTS: SignupWindowFields = {
  staff_signup_lead_minutes: null,
  contributor_signup_lead_minutes: null,
  contributor_min_points: 1,
  signup_close_mode: 'roll_call',
  signup_deadline_hours: null,
};

interface SignupWindowRefineValues {
  signup_open_mode: SignupOpenMode;
  signups_open_hours_before: number;
  signup_deadline_hours: number | null;
}

/** zod superRefine: sign-ups must close after they open. */
export function refineSignupWindow(
  values: SignupWindowRefineValues,
  ctx: {
    addIssue: (issue: {
      code: 'custom';
      path: string[];
      message: string;
    }) => void;
  },
): void {
  const deadline = values.signup_deadline_hours;
  if (values.signup_open_mode !== 'scheduled' || deadline == null) return;
  if (deadline >= values.signups_open_hours_before) {
    ctx.addIssue({
      code: 'custom',
      path: ['signup_deadline_hours'],
      message: `Sign-ups would close before they open: they open ${values.signups_open_hours_before} hours before the start, so use fewer hours`,
    });
  }
}

export const RESTRICTED_MEMBER_POLICIES = [
  'ignore',
  'maybe_only',
  'block',
] as const;
export type RestrictedMemberPolicy =
  (typeof RESTRICTED_MEMBER_POLICIES)[number];
export const RESTRICTED_MEMBER_POLICY_LABELS: Record<
  RestrictedMemberPolicy,
  string
> = {
  ignore: 'Sign up as usual',
  maybe_only: 'Maybe only',
  block: 'Cannot sign up',
};

export const MEMBERSHIP_REQUIREMENTS = [
  'none',
  'org_member',
  'discord_guild',
  'discord_role',
] as const;
export type MembershipRequirement = (typeof MEMBERSHIP_REQUIREMENTS)[number];
export const MAX_MEMBERSHIP_ROLES = 25;

export const INELIGIBLE_SIGNUP_HANDLINGS = [
  'pending_approval',
  'refuse',
] as const;
export type IneligibleSignupHandling =
  (typeof INELIGIBLE_SIGNUP_HANDLINGS)[number];

export const signupAdmissionConfigSchema = z.object({
  ineligible_signup_handling: z.enum(INELIGIBLE_SIGNUP_HANDLINGS).optional(),
  restricted_member_policy: z.enum(RESTRICTED_MEMBER_POLICIES).optional(),
  refusal_fix_channel_id: z
    .string()
    .max(20)
    .regex(/^(\d{17,20})?$/)
    .optional(),
  refusal_fix_label: z.string().trim().min(1).max(100).optional(),
  refusal_fix_host_fallback: z.boolean().optional(),
  membership_requirement: z.enum(MEMBERSHIP_REQUIREMENTS).optional(),
  membership_discord_role_ids: z
    .array(z.string().regex(/^\d{17,20}$/))
    .max(MAX_MEMBERSHIP_ROLES)
    .optional(),
});

/** Mirrors validate_membership_settings: role mode needs at least one role. */
export function refineMembership(
  values: Pick<
    z.input<typeof signupAdmissionConfigSchema>,
    'membership_requirement' | 'membership_discord_role_ids'
  >,
  ctx: z.RefinementCtx,
): void {
  if (
    values.membership_requirement === 'discord_role' &&
    !values.membership_discord_role_ids?.length
  ) {
    ctx.addIssue({
      code: 'custom',
      path: ['membership_discord_role_ids'],
      message: 'Pick at least one Discord role.',
    });
  }
}

export const PROOF_MAX_AGE_DAYS_MAX = 365;

/** Steam ID and proof requirements (#505); mirrors EventConfigMixin. */
const steamProofConfigShape = {
  require_steam_id_for_steam_games: z.boolean().default(false),
  require_steam_id_when_skill_gated: z.boolean().default(false),
  require_validated_proof: z.boolean().default(false),
  proof_max_age_days: z
    .number({ error: 'Enter a number of days' })
    .int()
    .min(1, 'At least 1 day')
    .max(PROOF_MAX_AGE_DAYS_MAX, `At most ${PROOF_MAX_AGE_DAYS_MAX} days`)
    .default(30),
};

const steamProofResponseShape = {
  require_steam_id_for_steam_games: z.boolean().default(false),
  require_steam_id_when_skill_gated: z.boolean().default(false),
  require_validated_proof: z.boolean().default(false),
  proof_max_age_days: z.number().default(30),
};

export const STEAM_PROOF_DEFAULTS = {
  require_steam_id_for_steam_games: false,
  require_steam_id_when_skill_gated: false,
  require_validated_proof: false,
  proof_max_age_days: 30,
};

export const eventSchema = z
  .object({
    id: z.number(),
    organization: z.number(),
    organization_name: z.string(),
    event_repeater: z.number().nullable(),
    event_repeater_name: z.string().nullable(),
    name: z.string(),
    description: z.string(),
    scheduled_at: z.string(),
    signups_open_at: z.string().nullable(),
    state: z.nativeEnum(EventState),
    tournament: z.number().nullable(),
    created_by: z.number().nullable(),
    created_at: z.string(),
    updated_at: z.string(),
    signup_count: z.number(),
    confirmed_count: z.number(),
    tournament_name: z.string(),
    tournament_league: z.number().nullable(),
    tournament_type: z.string(),
    game_type: z.number(),
    draft_type: z.string(),
    game_mode: z.string(),
    custom_game_name: z.string(),
    captains_draft_time: z.number(),
    lobby_steam_league_id: z.number().nullable(),
    people_per_team: z.number(),
    number_of_teams: z.number().nullable(),
    tournament_date: z.string().nullable(),
    timezone: z.string(),
    min_players: z.number().nullable(),
    max_players: z.number().nullable(),
    signup_deadline_hours: z.number().nullable(),
    allow_team_signups: z.boolean(),
    allow_user_signups: z.boolean(),
    allow_on_behalf_signups: z.boolean().default(false),
    auto_approve: z.boolean(),
    auto_confirm: z.boolean(),
    require_mmr_verified: z.boolean(),
    require_steam_id: z.boolean(),
    require_profile_complete: z.boolean(),
    ...steamProofResponseShape,
    steam_id_required: z.boolean().optional(),
    roll_call_enabled: z.boolean(),
    roll_call_mode: z.enum(ROLL_CALL_MODES),
    signup_open_mode: z.enum(SIGNUP_OPEN_MODES).default('manual'),
    signups_open_hours_before: z.number().default(72),
    staff_signup_lead_minutes: z.number().nullable().default(null),
    contributor_signup_lead_minutes: z.number().nullable().default(null),
    contributor_min_points: z.number().default(1),
    signup_close_mode: z.enum(SIGNUP_CLOSE_MODES).default('roll_call'),
    allow_active_mmr: z.boolean(),
    allow_previous_rank: z.boolean(),
    allow_battlecup_rating: z.boolean(),
    discord_create_event: z.boolean(),
    discord_sync_signups: z.boolean(),
    discord_event_title: z.string(),
    discord_event_description: z.string(),
    discord_event_info: z.string(),
    discord_signup_reminder: z.boolean(),
    discord_signup_reminder_hours: z.number(),
    discord_confirm_attendance: z.boolean(),
    discord_confirm_attendance_hours: z.number(),
    discord_profile_reminder: z.boolean(),
    discord_profile_reminder_hours: z.number(),
    discord_mark_interested: z.boolean(),
    discord_post_signups: z.boolean(),
    discord_post_signups_channel_id: z.string(),
    discord_announcement: z.boolean(),
    discord_announcement_channel_id: z.string(),
    discord_announcement_hours: z.number(),
    discord_confirm_attendance_channel_id: z.string().default(''),
    discord_profile_reminder_channel_id: z.string().default(''),
    discord_new_event_channel_id: z.string().default(''),
    discord_announcement_role_ids: z.array(z.string()).default([]),
    discord_signup_role_ids: z.array(z.string()).default([]),
    discord_start_mention: z.boolean().default(false),
    discord_start_mention_minutes: z.number().int().min(1).default(15),
    discord_start_mention_scope: z
      .enum(START_MENTION_SCOPES)
      .default('all_active'),
    discord_subscriber_dm: z.boolean().optional(),
    discord_subscriber_dm_hours: z.number().optional(),
    discord_require_rank_screenshot: z.boolean(),
    discord_require_battlecup_screenshot: z.boolean(),
    min_mmr: z.number().nullable(),
    ready_check_scope: z.enum(READY_CHECK_SCOPES).optional(),
    ready_check_open_minutes: z.number().int().optional(),
    ready_check_escalation_minutes: z.number().int().optional(),
    ready_check_close_minutes: z.number().int().optional(),
    ready_check_chase_minutes: z.number().int().nullable().optional(),
    ready_check_min_completion_pct: z.number().int().optional(),
    ready_check_low_completion_action: z
      .enum(LOW_COMPLETION_ACTIONS)
      .optional(),
    ready_check_notify_on_signup: z.boolean().optional(),
    ready_check_drop_notice: z.boolean().optional(),
    start_cull_enabled: z.boolean().optional(),
    start_cull_minutes_after: z.number().int().optional(),
    post_cull_fill_mode: z.enum(POST_CULL_FILL_MODES).optional(),
    line_withdraw_forfeits: z.boolean().optional(),
    line_switch_restamps: z.boolean().optional(),
    staff_reason_policy: z.enum(STAFF_REASON_POLICIES).optional(),
    ...signupAdmissionConfigSchema.shape,
    allow_spot_transfer: z.boolean().optional(),
    event_voice_channel_id: z.string().optional(),
    voice_presence_confirms: z.boolean().optional(),
    is_off_schedule: z.boolean().optional(),
    // dota_lobby settings (the password itself is never in event payloads).
    dota_lobby_mode: z.enum(['off', 'manual', 'auto']).default('off'),
    dota_lobby_launch: z.enum(['manual', 'auto']).default('manual'),
    dota_lobby_region: z.string().default(''),
    discord_send_lobby_info: z.boolean().default(false),
    dota_lobby_password_mode: z.enum(['random', 'fixed']).default('random'),
    draft_timer_enabled: z.boolean().optional(),
    draft_grace_time_ms: z.number().int().optional(),
    draft_reserve_time_ms: z.number().int().optional(),
    draft_timeout_action: z.string().optional(),
    hero_timer_enabled: z.boolean().optional(),
    hero_grace_time_ms: z.number().int().optional(),
    hero_reserve_time_ms: z.number().int().optional(),
    hero_draft_config: HeroDraftSelectionSchema.optional(),
    hero_draft_config_status: HeroDraftConfigStatusSchema.optional(),
    user_can_manage: z.boolean().default(false),
    // Leadership viewer flags, absent while locked or anonymous.
    can_review_captains: z.boolean().optional(),
    pending_captain_reviews: z.number().int().optional(),
    ends_at: z.string().nullable().default(null),
    host: eventStaffUserSchema.nullable().default(null),
    helpers: z.array(eventStaffUserSchema).default([]),
    contributions_awarded_at: z.string().nullable().default(null),
    user_can_manage_event_staff: z.boolean().default(false),
    user_is_series_admin_only: z.boolean().optional(),
    // Viewer the user_can_manage* flags were computed for.
    manage_viewer_pk: z.number().int().nullable().optional(),
    user_is_event_operator: z.boolean().default(false),
    can_manage_discord_channels: z.boolean().optional(),
    roster_template: RosterTemplateSchema.nullable().optional(),
    maybe_placement: z.enum(MAYBE_PLACEMENTS).optional(),
    multi_roster_fit: z.enum(MULTI_ROSTER_FITS).optional(),
    pre_cull_promotion: z.enum(PRE_CULL_PROMOTIONS).optional(),
    allow_single_game_signups: z.boolean().optional(),
    rosters: z.array(EventRosterOutSchema).optional(),
    _warning: z.string().optional(),
  })
  .superRefine((val, ctx) => {
    // Single events have no subscriber list — discord_signup_reminder DMs
    // subscribed users, which is a series-level concept on EventRepeater.
    // Mirrors the backend EventSerializer.validate rejection.
    if (val.event_repeater === null && val.discord_signup_reminder === true) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['discord_signup_reminder'],
        message:
          'Signup reminder DMs require a recurring event series — single events have no subscribers.',
      });
    }
  });

export type EventType = z.infer<typeof eventSchema>;

// backend/events/serializers.py EventSerializer, plus the viewer fields events/views.py adds.
// backend/events/constants.py RosterPlacement.
export const ROSTER_PLACEMENTS = [
  'main',
  'fill',
  'awaiting_sort',
  'out_of_range',
  'none',
] as const;

export const eventResponseSchema = z.object({
  id: z.number(),
  organization: z.number(),
  organization_name: z.string(),
  event_repeater: z.number().nullable(),
  event_repeater_name: z.string().nullable(),
  name: z.string(),
  description: z.string(),
  scheduled_at: z.string(),
  ends_at: z.string().nullable(),
  signups_open_at: z.string().nullable(),
  state: z.enum(EventState),
  host: eventStaffUserSchema.nullable(),
  helpers: z.array(eventStaffUserSchema),
  contributions_awarded_at: z.string().nullable(),
  conduct_finalized_at: z.string().nullable(),
  tournament: z.number().nullable(),
  created_by: z.number().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  signup_count: z.number(),
  confirmed_count: z.number(),
  tournament_name: z.string(),
  tournament_league: z.number().nullable(),
  tournament_type: z.string(),
  game_type: z.number(),
  draft_type: z.string(),
  people_per_team: z.number(),
  number_of_teams: z.number().nullable(),
  tournament_date: z.string().nullable(),
  game_mode: z.string(),
  custom_game_name: z.string(),
  captains_draft_time: z.number(),
  lobby_steam_league_id: z.number().nullable(),
  draft_timer_enabled: z.boolean(),
  draft_grace_time_ms: z.number(),
  draft_reserve_time_ms: z.number(),
  draft_timeout_action: z.string(),
  hero_timer_enabled: z.boolean(),
  hero_grace_time_ms: z.number(),
  hero_reserve_time_ms: z.number(),
  timezone: z.string(),
  min_players: z.number().nullable(),
  max_players: z.number().nullable(),
  signup_deadline_hours: z.number().nullable(),
  allow_team_signups: z.boolean(),
  allow_user_signups: z.boolean(),
  allow_on_behalf_signups: z.boolean().default(false),
  auto_approve: z.boolean(),
  auto_confirm: z.boolean(),
  require_mmr_verified: z.boolean(),
  require_steam_id: z.boolean(),
  require_profile_complete: z.boolean(),
  ...steamProofResponseShape,
  steam_id_required: z.boolean().optional(),
  roll_call_enabled: z.boolean(),
  roll_call_mode: z.enum(ROLL_CALL_MODES),
  allow_active_mmr: z.boolean(),
  allow_previous_rank: z.boolean(),
  allow_battlecup_rating: z.boolean(),
  signup_open_mode: z.enum(SIGNUP_OPEN_MODES),
  signups_open_hours_before: z.number(),
  staff_signup_lead_minutes: z.number().nullable(),
  contributor_signup_lead_minutes: z.number().nullable(),
  contributor_min_points: z.number(),
  signup_close_mode: z.enum(SIGNUP_CLOSE_MODES),
  ready_check_scope: z.enum(READY_CHECK_SCOPES),
  ready_check_open_minutes: z.number(),
  ready_check_escalation_minutes: z.number(),
  ready_check_close_minutes: z.number(),
  ready_check_chase_minutes: z.number().nullable(),
  ready_check_min_completion_pct: z.number(),
  ready_check_low_completion_action: z.enum(LOW_COMPLETION_ACTIONS),
  ready_check_notify_on_signup: z.boolean(),
  ready_check_drop_notice: z.boolean(),
  start_cull_enabled: z.boolean(),
  start_cull_minutes_after: z.number(),
  post_cull_fill_mode: z.enum(POST_CULL_FILL_MODES),
  line_withdraw_forfeits: z.boolean().optional(),
  line_switch_restamps: z.boolean().optional(),
  staff_reason_policy: z.enum(STAFF_REASON_POLICIES).optional(),
  ...signupAdmissionConfigSchema.shape,
  allow_spot_transfer: z.boolean().optional(),
  roster_template: RosterTemplateSchema.nullable().optional(),
  maybe_placement: z.enum(MAYBE_PLACEMENTS).optional(),
  multi_roster_fit: z.enum(MULTI_ROSTER_FITS).optional(),
  pre_cull_promotion: z.enum(PRE_CULL_PROMOTIONS).optional(),
  allow_single_game_signups: z.boolean().optional(),
  rosters: z.array(EventRosterOutSchema).optional(),
  discord_create_event: z.boolean(),
  discord_sync_signups: z.boolean(),
  discord_event_title: z.string(),
  discord_event_description: z.string(),
  discord_event_info: z.string(),
  discord_signup_reminder: z.boolean(),
  discord_signup_reminder_hours: z.number(),
  discord_confirm_attendance: z.boolean(),
  discord_confirm_attendance_hours: z.number(),
  discord_profile_reminder: z.boolean(),
  discord_profile_reminder_hours: z.number(),
  discord_mark_interested: z.boolean(),
  discord_post_signups: z.boolean(),
  discord_post_signups_channel_id: z.string(),
  discord_announcement: z.boolean(),
  discord_announcement_channel_id: z.string(),
  discord_announcement_hours: z.number(),
  discord_confirm_attendance_channel_id: z.string().default(''),
  discord_profile_reminder_channel_id: z.string().default(''),
  discord_new_event_channel_id: z.string().default(''),
  discord_announcement_role_ids: z.array(z.string()),
  discord_signup_role_ids: z.array(z.string()),
  discord_start_mention: z.boolean(),
  discord_start_mention_minutes: z.number(),
  discord_start_mention_scope: z.enum(START_MENTION_SCOPES),
  discord_require_rank_screenshot: z.boolean(),
  discord_require_battlecup_screenshot: z.boolean(),
  min_mmr: z.number().nullable(),
  event_voice_channel_id: z.string(),
  voice_presence_confirms: z.boolean(),
  auto_create_hero_drafts: z.boolean(),
  hero_draft_config: HeroDraftSelectionSchema.optional(),
  hero_draft_config_status: HeroDraftConfigStatusSchema.optional(),
  discord_send_draft_link: z.boolean(),
  discord_send_herodraft_link: z.boolean(),
  dota_lobby_mode: z.enum(['off', 'manual', 'auto']),
  dota_lobby_launch: z.enum(['manual', 'auto']),
  dota_lobby_region: z.string(),
  discord_send_lobby_info: z.boolean(),
  dota_lobby_password_mode: z.enum(['random', 'fixed']),
  user_can_manage: z.boolean(),
  user_can_manage_event_staff: z.boolean(),
  user_is_series_admin_only: z.boolean().optional(),
  manage_viewer_pk: z.number().int().nullable(),
  user_is_event_operator: z.boolean().default(false),
  can_manage_discord_channels: z.boolean().optional(),
  is_off_schedule: z.boolean(),
  can_review_captains: z.boolean().optional(),
  pending_captain_reviews: z.number().int().optional(),
});

export type EventResponse = z.infer<typeof eventResponseSchema>;

// backend/events/serializers.py EventSlimSerializer, plus the viewer fields events/views.py adds.
export const eventListItemSchema = eventResponseSchema
  .pick({
    id: true,
    organization: true,
    organization_name: true,
    name: true,
    scheduled_at: true,
    ends_at: true,
    state: true,
    game_type: true,
    tournament_name: true,
    tournament_league: true,
    tournament_type: true,
    draft_type: true,
    people_per_team: true,
    number_of_teams: true,
    signup_count: true,
    confirmed_count: true,
    event_repeater: true,
    is_off_schedule: true,
    discord_announcement: true,
    discord_announcement_hours: true,
    discord_announcement_channel_id: true,
    discord_signup_reminder: true,
    discord_signup_reminder_hours: true,
    discord_confirm_attendance: true,
    discord_confirm_attendance_hours: true,
    discord_profile_reminder: true,
    discord_profile_reminder_hours: true,
    discord_start_mention: true,
    discord_start_mention_minutes: true,
    ready_check_scope: true,
    ready_check_open_minutes: true,
    ready_check_escalation_minutes: true,
    ready_check_close_minutes: true,
    ready_check_chase_minutes: true,
    ready_check_min_completion_pct: true,
    ready_check_low_completion_action: true,
    ready_check_notify_on_signup: true,
    ready_check_drop_notice: true,
    start_cull_enabled: true,
    start_cull_minutes_after: true,
    post_cull_fill_mode: true,
    event_voice_channel_id: true,
    voice_presence_confirms: true,
  })
  .extend({
    user_can_manage: z.boolean().optional(),
    user_can_manage_event_staff: z.boolean().optional(),
    manage_viewer_pk: z.number().int().nullable().optional(),
  });

export type EventListItem = z.infer<typeof eventListItemSchema>;

export const ELIGIBILITY_SEVERITIES =
  ReasonPayloadSchema.shape.severity.options;

const FIX_DEFAULTS = {
  url: null,
  label: null,
  channel_id: null,
  user_id: null,
  discord_user_id: null,
  available_at: null,
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function normalizeFix(value: unknown): unknown {
  return isRecord(value) ? { ...FIX_DEFAULTS, ...value } : value;
}

/** Mirror ReasonPayload.normalize_fixes: legacy rows carry one bare `fix`. */
function normalizeReason(value: unknown): unknown {
  if (!isRecord(value)) return value;
  if ('fixes' in value && !Array.isArray(value.fixes)) return value;
  const fixes = Array.isArray(value.fixes)
    ? value.fixes.map(normalizeFix)
    : value.fix != null
      ? [normalizeFix(value.fix)]
      : [];
  return { params: {}, ...value, fixes, fix: fixes[0] ?? null };
}

// ReasonPayloadSchema is generated from backend events/eligibility_contract/schemas.py.
export const eligibilityReasonSchema = z.preprocess(
  normalizeReason,
  ReasonPayloadSchema,
);

export const signupRefusalSchema = z.object({
  error: SignupRefusalPayloadSchema.shape.error,
  reasons: z.array(eligibilityReasonSchema),
  code: z.string().optional(),
  field: z.string().optional(),
});

export type FixAction = FixActionPayload;
export type SignupRefusal = z.infer<typeof signupRefusalSchema>;
export type EligibilityReason = z.infer<typeof eligibilityReasonSchema>;

export const eventEligibilitySchema = z.object({
  admissible: z.boolean(),
  reasons: z.array(eligibilityReasonSchema),
  has_registered_steam_id: z.boolean(),
});

export type EventEligibility = z.infer<typeof eventEligibilitySchema>;

export const eventSignupSchema = z.object({
  id: z.number(),
  event: z.number(),
  user: z.number(),
  username: z.string().nullable(),
  user_avatar: z.string().nullable(),
  user_data: z
    .object({
      pk: z.number(),
      username: z.string().nullable(),
      nickname: z.string().nullable(),
      avatar: z.string().nullable(),
      discordId: z.string().nullable(),
      discordNickname: z.string().nullable(),
      positions: z
        .object({
          carry: z.number(),
          mid: z.number(),
          offlane: z.number(),
          soft_support: z.number(),
          hard_support: z.number(),
        })
        .nullable(),
      steam_account_id: z.number().nullable(),
      steam_account_verified: z.boolean().optional(),
      steam_account_verified_at: z.string().nullable().optional(),
      steam_account_verified_org_name: z.string().nullable().optional(),
      steam_account_exists_checked: z.boolean().optional(),
      avatarUrl: z.string().nullable(),
      mmr_game_type: z.number().nullable().optional(),
    })
    .nullable(),
  dota_profile: z
    .object({
      positions: z.object({
        pos_1: z.boolean(),
        pos_2: z.boolean(),
        pos_3: z.boolean(),
        pos_4: z.boolean(),
        pos_5: z.boolean(),
      }),
      rank_status: z.string(),
      rank_medal: z.string().nullable(),
      mmr: z.number().nullable(),
      rank_screenshot: z.string().nullable(),
      battlecup_screenshot: z.string().nullable(),
      battle_cup_tier: z.number().nullable(),
      rank_proof_validated_at: z.string().nullable().optional(),
      battlecup_proof_validated_at: z.string().nullable().optional(),
      mmr_verified_at: z.string().nullable().optional(),
    })
    .nullable(),
  org_user_mmr: z.number().nullable().default(null),
  org_user_game_mmrs: z
    .record(z.string(), z.number().int().min(0))
    .nullable()
    .optional(),
  self_reported_rank: z.string().nullable().optional(),
  self_reported_rank_date: z.string().nullable().optional(),
  org_user_pk: z.number().nullable().default(null),
  organization: z.number().nullable().default(null),
  suggested_mmr: z.number().int().nullable(),
  suggested_mmr_range: z.tuple([z.number().int(), z.number().int()]).nullable(),
  suggested_mmr_range_source: z.enum([
    'medal',
    'battle_cup',
    'fallback',
    'none',
  ]),
  event_team: z.number().nullable(),
  signup_type: z.string(),
  status: z.string(),
  holds_seat: z.boolean().optional(),
  can_void_withdrawal: z.boolean().optional(),
  unmet_requirements: z.array(z.string()).optional(),
  eligibility_reasons: z.array(eligibilityReasonSchema).optional(),
  eligibility_checked_at: z.string().nullable().optional(),
  can_verify_steam_account: z.boolean().optional(),
  waitlist_position: z.number().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  signed_up_at: z.string().nullable().default(null),
  commitment: z
    .enum([Commitment.MAIN, Commitment.MAYBE])
    .default(Commitment.MAIN),
  rsvp_class: z.string().default('standard'),
  first_signed_up_at: z.string().nullable().default(null),
  line_rank: z.number().int().nullable().default(null),
  // Kept current by the placement engine.
  roster: z.number().int().nullable().default(null),
  placement: z.enum(ROSTER_PLACEMENTS).default('none'),
  fill_tier: z.number().int().nullable().default(null),
  placement_locked: z.boolean().default(false),
  forced: z.boolean().default(false),
  priority_role_id: z.string().default(''),
  placed_at: z.string().nullable().default(null),
  friend_id_status: z.enum(['not_found', 'unconfirmed']).nullable().optional(),
});

export type EventSignupType = z.infer<typeof eventSignupSchema>;

// backend/events/signups/views.py signup(): 201 body.
export const signupUserSteamSchema = z.object({
  steam_account_id: z.number().nullable(),
  steam_account_exists_checked: z.boolean(),
  steam_account_not_found: z.boolean(),
});

export type SignupUserSteam = z.infer<typeof signupUserSteamSchema>;

export const signupResponseSchema = eventSignupSchema.extend({
  friend_id_notice: z.string().nullable().default(null),
  user_steam: signupUserSteamSchema.nullable().default(null),
});

export type SignupResponse = z.infer<typeof signupResponseSchema>;

export const FRIEND_ID_NOT_FOUND_CODE = 'steam_account_not_found';

export const eventTeamSchema = z.object({
  id: z.number(),
  event: z.number(),
  name: z.string(),
  captain: z.number(),
  captain_name: z.string().nullable(),
  member_count: z.number(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type EventTeamType = z.infer<typeof eventTeamSchema>;

export const Frequency = {
  DAILY: 'daily',
  WEEKLY: 'weekly',
  EVERY_TWO_WEEKS: 'every_two_weeks',
  MONTHLY: 'monthly',
} as const;

export const FREQUENCY_LABELS: Record<string, string> = {
  [Frequency.DAILY]: 'Daily',
  [Frequency.WEEKLY]: 'Weekly',
  [Frequency.EVERY_TWO_WEEKS]: 'Every Two Weeks',
  [Frequency.MONTHLY]: 'Monthly',
};

/** Compact forms for fixed-width columns, where slicing FREQUENCY_LABELS yields "Dail"/"Mont"/"Ever". */
export const FREQUENCY_SHORT_LABELS: Record<string, string> = {
  [Frequency.DAILY]: 'Day',
  [Frequency.WEEKLY]: 'Wk',
  [Frequency.EVERY_TWO_WEEKS]: '2wk',
  [Frequency.MONTHLY]: 'Mo',
};

export const DAY_LABELS = [
  'Sunday',
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
];

export { EVENT_TIMEZONES as COMMON_TIMEZONES } from '~/lib/timezones';

/**
 * Convert a naive datetime-local string to UTC ISO string using the given IANA timezone.
 * datetime-local gives "2026-03-29T19:00" — this interprets it as 7 PM in the given tz
 * and converts to UTC for the API.
 *
 * Uses Intl.DateTimeFormat to compute the UTC offset for the target timezone at the
 * given date/time, which correctly handles DST transitions.
 */
export function localToUTC(datetimeLocal: string, timezone: string): string {
  if (!datetimeLocal || !timezone) return datetimeLocal;

  // Parse the naive datetime parts (YYYY-MM-DDTHH:MM)
  const [datePart, timePart] = datetimeLocal.split('T');
  const [year, month, day] = datePart.split('-').map(Number);
  const [hour, minute] = (timePart || '00:00').split(':').map(Number);

  // Create a UTC date with these exact numbers
  const utcGuess = Date.UTC(year, month - 1, day, hour, minute);

  // Find what that UTC instant looks like in the target timezone
  const fmt = new Intl.DateTimeFormat('en-US', {
    timeZone: timezone,
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: 'numeric',
    minute: 'numeric',
    hour12: false,
  });
  const parts = Object.fromEntries(
    fmt.formatToParts(new Date(utcGuess)).map((p) => [p.type, p.value]),
  );
  const tzHour = Number(parts.hour === '24' ? '0' : parts.hour);
  const tzMinute = Number(parts.minute);
  const tzDay = Number(parts.day);

  // Offset = difference between what we want (utcGuess) and what the tz shows for
  // that same instant, taken from the full date so month/year boundaries hold.
  const tzAsUtc = Date.UTC(
    Number(parts.year),
    Number(parts.month) - 1,
    tzDay,
    tzHour,
    tzMinute,
  );
  return new Date(utcGuess + (utcGuess - tzAsUtc)).toISOString();
}

/** Format a UTC instant as a datetime-local value in the given IANA timezone. */
export function utcToLocalInput(
  iso: string | null | undefined,
  timezone: string,
): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  let fmt: Intl.DateTimeFormat;
  try {
    fmt = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone || 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    });
  } catch {
    return utcToLocalInput(iso, 'UTC');
  }
  const parts = Object.fromEntries(
    fmt.formatToParts(date).map((p) => [p.type, p.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

function naiveLocalToEpoch(value: string): number {
  const [datePart, timePart] = value.split('T');
  const [year, month, day] = datePart.split('-').map(Number);
  const [hour, minute] = (timePart || '00:00').split(':').map(Number);
  return Date.UTC(year, month - 1, day, hour, minute);
}

interface EventEndValues {
  scheduled_at?: string;
  event_ends_at?: string;
}

interface EventEndIssueContext {
  addIssue: (issue: {
    code: 'custom';
    path: string[];
    message: string;
  }) => void;
}

/** zod superRefine: an event end, when set, is strictly after its start (both in the event timezone). */
export function refineEventEnd(
  values: EventEndValues,
  ctx: EventEndIssueContext,
): void {
  if (!values.event_ends_at || !values.scheduled_at) return;
  if (
    naiveLocalToEpoch(values.event_ends_at) <=
    naiveLocalToEpoch(values.scheduled_at)
  ) {
    ctx.addIssue({
      code: 'custom',
      path: ['event_ends_at'],
      message: 'End must be after start',
    });
  }
}

/** Whether members may add themselves; the roster rule is in readyCheckConfigSchema. */
export const signupRulesSchema = z.object({
  allow_user_signups: z.boolean(),
  allow_on_behalf_signups: z.boolean().default(false),
});

export const SIGNUP_RULES_DEFAULTS = {
  allow_user_signups: true,
  allow_on_behalf_signups: false,
} as const;

/** Line-order rules, the staff reason policy and whether members may give their place away. */
export const signupLineSchema = z.object({
  line_withdraw_forfeits: z.boolean(),
  line_switch_restamps: z.boolean(),
  staff_reason_policy: z.enum(STAFF_REASON_POLICIES),
  allow_spot_transfer: z.boolean(),
});

export type SignupLineFields = z.infer<typeof signupLineSchema>;

export const SIGNUP_LINE_DEFAULTS = {
  line_withdraw_forfeits: true,
  line_switch_restamps: true,
  staff_reason_policy: 'optional',
  allow_spot_transfer: false,
} as const;

export const discordConfigSchema = z
  .object({
    discord_create_event: z.boolean(),
    discord_sync_signups: z.boolean(),
    discord_event_title: z.string(),
    discord_event_description: z.string(),
    discord_event_info: z.string(),
    discord_signup_reminder: z.boolean(),
    discord_signup_reminder_hours: z.number().int().min(1),
    discord_confirm_attendance: z.boolean(),
    discord_confirm_attendance_hours: z.number().int().min(1),
    discord_profile_reminder: z.boolean(),
    discord_profile_reminder_hours: z.number().int().min(1),
    discord_mark_interested: z.boolean(),
    discord_post_signups: z.boolean(),
    discord_post_signups_channel_id: z.string(),
    discord_announcement: z.boolean(),
    discord_announcement_channel_id: z.string(),
    discord_announcement_hours: z.number().int().min(1),
    discord_confirm_attendance_channel_id: z.string(),
    discord_profile_reminder_channel_id: z.string(),
    discord_new_event_channel_id: z.string(),
    discord_announcement_role_ids: z.array(z.string()).default([]),
    discord_signup_role_ids: z.array(z.string()).default([]),
    discord_start_mention: z.boolean().default(false),
    discord_start_mention_minutes: z.number().int().min(1).default(15),
    discord_start_mention_scope: z
      .enum(START_MENTION_SCOPES)
      .default('all_active'),
    discord_subscriber_dm: z.boolean().optional(),
    discord_subscriber_dm_hours: z.number().int().min(1).optional(),
    discord_require_rank_screenshot: z.boolean(),
    discord_require_battlecup_screenshot: z.boolean(),
    min_mmr: z.number().int().min(0).nullable(),
    allow_active_mmr: z.boolean(),
    allow_previous_rank: z.boolean(),
    allow_battlecup_rating: z.boolean(),
    // Generic approval requirements rendered by ApprovalConfigSection; a field
    // missing here is silently dropped from create/edit submissions.
    require_steam_id: z.boolean(),
    require_mmr_verified: z.boolean(),
    require_profile_complete: z.boolean(),
    ...steamProofConfigShape,
  })
  .merge(signupRulesSchema)
  .merge(signupLineSchema)
  .merge(signupAdmissionConfigSchema);

export const DISCORD_CONFIG_DEFAULTS = {
  ineligible_signup_handling: 'pending_approval',
  restricted_member_policy: 'ignore' as RestrictedMemberPolicy,
  refusal_fix_channel_id: '',
  refusal_fix_label: 'Ask an event host',
  refusal_fix_host_fallback: true,
  membership_requirement: 'none' as MembershipRequirement,
  membership_discord_role_ids: [] as string[],
  discord_create_event: false,
  discord_sync_signups: false,
  discord_event_title: '',
  discord_event_description: '',
  discord_event_info: '',
  discord_signup_reminder: true,
  discord_signup_reminder_hours: 24,
  discord_confirm_attendance: false,
  discord_confirm_attendance_hours: 2,
  discord_profile_reminder: false,
  discord_profile_reminder_hours: 24,
  discord_mark_interested: false,
  discord_post_signups: false,
  discord_post_signups_channel_id: '',
  discord_announcement: false,
  discord_announcement_channel_id: '',
  discord_announcement_hours: 24,
  discord_confirm_attendance_channel_id: '',
  discord_profile_reminder_channel_id: '',
  discord_new_event_channel_id: '',
  discord_announcement_role_ids: [] as string[],
  discord_signup_role_ids: [] as string[],
  discord_start_mention: false,
  discord_start_mention_minutes: 15,
  discord_start_mention_scope: 'all_active' as StartMentionScope,
  discord_require_rank_screenshot: false,
  discord_require_battlecup_screenshot: false,
  min_mmr: null as number | null,
  allow_active_mmr: true,
  allow_previous_rank: true,
  allow_battlecup_rating: true,
  // Generic approval requirements (ApprovalConfigSection).
  require_steam_id: false,
  require_mmr_verified: false,
  require_profile_complete: false,
  ...STEAM_PROOF_DEFAULTS,
  ...SIGNUP_RULES_DEFAULTS,
  ...SIGNUP_LINE_DEFAULTS,
} as const;

/**
 * dota_lobby settings a series hands to its events and their tournaments.
 * Defaults keep form resets that predate these fields valid. The fixed
 * password is write-only on the API; refineLobbyPassword validates it.
 */
export const dotaLobbyConfigSchema = z.object({
  dota_lobby_mode: z.enum(['off', 'manual', 'auto']).default('off'),
  dota_lobby_launch: z.enum(['manual', 'auto']).default('manual'),
  dota_lobby_region: z
    .string()
    .max(32, 'Region is at most 32 characters')
    .default(''),
  discord_send_lobby_info: z.boolean().default(false),
  dota_lobby_password_mode: z.enum(['random', 'fixed']).default('random'),
  dota_lobby_password: z.string().default(''),
  // Form-only: the saved password is already fixed, so an empty field keeps it.
  dota_lobby_password_saved: z.boolean().default(false),
});

export const DOTA_LOBBY_CONFIG_DEFAULTS = {
  dota_lobby_mode: 'off',
  dota_lobby_launch: 'manual',
  dota_lobby_region: '',
  discord_send_lobby_info: false,
  dota_lobby_password_mode: 'random',
  dota_lobby_password: '',
  dota_lobby_password_saved: false,
} as const;

const minutes = (min: number, max: number) =>
  z.number().int().min(min).max(max);

/** Mandatory RSVP Confirmation settings; bounds mirror READY_CHECK_FIELD_RANGES. */
export const readyCheckConfigSchema = z.object({
  roll_call_enabled: z.boolean().default(false),
  roll_call_mode: z.enum(ROLL_CALL_MODES).default('manual'),
  auto_confirm: z.boolean().default(false),
  ready_check_scope: z.enum(READY_CHECK_SCOPES).default('main_only'),
  ready_check_open_minutes: minutes(1, 1440).default(120),
  ready_check_escalation_minutes: minutes(0, 1440).default(30),
  ready_check_close_minutes: minutes(0, 1440).default(10),
  ready_check_chase_minutes: minutes(1, 1440).nullable().default(30),
  ready_check_min_completion_pct: minutes(0, 100).default(70),
  ready_check_low_completion_action: z
    .enum(LOW_COMPLETION_ACTIONS)
    .default('non_binding'),
  ready_check_notify_on_signup: z.boolean().default(true),
  ready_check_drop_notice: z.boolean().default(true),
  start_cull_enabled: z.boolean().default(false),
  start_cull_minutes_after: minutes(0, 120).default(1),
  post_cull_fill_mode: z.enum(POST_CULL_FILL_MODES).default('line_order'),
  event_voice_channel_id: z
    .string()
    .regex(DISCORD_ID_REGEX, 'Must be a valid Discord snowflake ID')
    .default(''),
  voice_presence_confirms: z.boolean().default(false),
});

export type ReadyCheckFields = z.infer<typeof readyCheckConfigSchema>;

export const READY_CHECK_CONFIG_DEFAULTS: ReadyCheckFields = {
  roll_call_enabled: false,
  roll_call_mode: 'manual',
  auto_confirm: false,
  ready_check_scope: 'main_only',
  ready_check_open_minutes: 120,
  ready_check_escalation_minutes: 30,
  ready_check_close_minutes: 10,
  ready_check_chase_minutes: 30,
  ready_check_min_completion_pct: 70,
  ready_check_low_completion_action: 'non_binding',
  ready_check_notify_on_signup: true,
  ready_check_drop_notice: true,
  start_cull_enabled: false,
  start_cull_minutes_after: 1,
  post_cull_fill_mode: 'line_order',
  event_voice_channel_id: '',
  voice_presence_confirms: false,
};

export const READY_CHECK_PRESET_ON = {
  roll_call_enabled: true,
  roll_call_mode: 'automatic',
  auto_confirm: false,
} as const;

/** Keys the create wizard copies from org defaults; never auto_confirm. */
export const READY_CHECK_PREFILL_KEYS = (
  Object.keys(READY_CHECK_CONFIG_DEFAULTS) as (keyof ReadyCheckFields)[]
).filter((key) => key !== 'auto_confirm');

const ROLL_CALL_RULE_FIELDS = ['roll_call_enabled', 'auto_confirm'] as const;
const TIMING_RULE_FIELDS = [
  'ready_check_open_minutes',
  'ready_check_escalation_minutes',
  'ready_check_close_minutes',
  'ready_check_chase_minutes',
] as const;
const VOICE_RULE_FIELDS = [
  'event_voice_channel_id',
  'start_cull_enabled',
  'voice_presence_confirms',
  'post_cull_fill_mode',
] as const;

const VOICE_CHANNEL_MESSAGES = {
  start_cull_enabled: 'The start cull needs an event voice channel.',
  voice_presence_confirms:
    'Voice presence confirms need an event voice channel.',
  post_cull_fill_mode: 'Filling by voice arrival needs an event voice channel.',
} as const;

/**
 * zod superRefine mirroring validate_ready_check_settings in the backend. With a
 * baseline, a rule group runs only when one of its fields differs from it.
 */
export function refineReadyCheck(
  values: ReadyCheckFields,
  ctx: z.RefinementCtx,
  opts?: {
    baseline?: Partial<ReadyCheckFields> | null;
    autoConfirmVisible?: boolean;
  },
): void {
  const baseline = opts?.baseline;
  const touched = (fields: readonly (keyof ReadyCheckFields)[]): boolean =>
    !baseline ||
    fields.some(
      (f) =>
        values[f] !==
        (baseline[f] === undefined
          ? READY_CHECK_CONFIG_DEFAULTS[f]
          : baseline[f]),
    );
  const fail = (path: keyof ReadyCheckFields, message: string): void => {
    ctx.addIssue({ code: 'custom', path: [path], message });
  };

  if (
    touched(ROLL_CALL_RULE_FIELDS) &&
    values.roll_call_enabled &&
    values.auto_confirm
  ) {
    fail(
      opts?.autoConfirmVisible ? 'auto_confirm' : 'roll_call_enabled',
      'Auto-confirm must be off while the ready check (roll call) is on: every member has to confirm themselves.',
    );
  }

  if (touched(TIMING_RULE_FIELDS)) {
    const open = values.ready_check_open_minutes;
    const close = values.ready_check_close_minutes;
    const escalation = values.ready_check_escalation_minutes;
    const chase = values.ready_check_chase_minutes;
    if (!(open > close)) {
      fail(
        'ready_check_close_minutes',
        'The check must close after it opens (close minutes must be fewer than open minutes).',
      );
    } else if (escalation && !(open > escalation && escalation >= close)) {
      fail(
        'ready_check_escalation_minutes',
        'Escalation must fall between open and close, or be 0 to turn it off.',
      );
    } else if (chase !== null && !(chase + close < open)) {
      fail(
        'ready_check_chase_minutes',
        'The chase falls before the check opens: chase + close must be less than open.',
      );
    }
  }

  if (touched(VOICE_RULE_FIELDS) && !values.event_voice_channel_id) {
    const triggers: [keyof typeof VOICE_CHANNEL_MESSAGES, boolean][] = [
      ['start_cull_enabled', values.start_cull_enabled],
      ['voice_presence_confirms', values.voice_presence_confirms],
      ['post_cull_fill_mode', values.post_cull_fill_mode === 'voice_arrival'],
    ];
    const hit = triggers.find(([, on]) => on);
    if (hit) fail(hit[0], VOICE_CHANNEL_MESSAGES[hit[0]]);
  }
}

/** Name and description shared by every event-family form. */
export const eventIdentitySchema = z.object({
  name: z.string().min(1, 'Name is required'),
  description: z.string(),
});

/** Tournament, lobby and timezone fields an event inherits from its template. */
export const eventTemplateSchema = z.object({
  tournament_name: z.string().min(1, 'Tournament name is required'),
  tournament_type: z.string(),
  game_type: z.number(),
  draft_type: z.string(),
  game_mode: z.string(),
  custom_game_name: z.string(),
  captains_draft_time: z.number().int().min(1),
  lobby_steam_league_id: z.number().nullable(),
  people_per_team: z.number().int().min(1),
  number_of_teams: z.number().int().min(2).nullable(),
  timezone: z.string().min(1, 'Timezone is required'),
});

export const createEventInputSchema = eventIdentitySchema
  .merge(eventTemplateSchema)
  .extend({
    scheduled_at: z.string(),
    organization: z.number(),
    tournament_league: z.number().nullable().optional(),
    discord_notify_new_events: z.boolean().optional(),
    // Recurring fields
    is_recurring: z.boolean(),
    frequency: z.string().optional(),
    day_of_week: z.number().int().min(0).max(6).optional(),
    time_of_day: z.string().optional(),
    starts_at: z.string().optional(),
    ends_at: z.string().optional(),
    generate_days_ahead: z.number().int().min(1),
    event_ends_at: z.string().optional(),
  })
  .merge(discordConfigSchema)
  .merge(dotaLobbyConfigSchema)
  .merge(readyCheckConfigSchema)
  .merge(signupOpenSchema)
  .merge(signupWindowSchema)
  .merge(rosterConfigSchema);

export type CreateEventInput = z.infer<typeof createEventInputSchema>;

// A one-off event inherits its schedule-shape from the series, so every
// recurring key is dropped. discord_notify_new_events lives on EventRepeater only.
export const createSeriesEventInputSchema = createEventInputSchema
  .omit({
    is_recurring: true,
    frequency: true,
    day_of_week: true,
    time_of_day: true,
    starts_at: true,
    ends_at: true,
    generate_days_ahead: true,
    organization: true,
    discord_notify_new_events: true,
    event_ends_at: true,
  })
  .merge(discordConfigSchema)
  .merge(dotaLobbyConfigSchema)
  .merge(readyCheckConfigSchema);

export type CreateSeriesEventInput = z.output<
  typeof createSeriesEventInputSchema
>;

export const editEventFormSchema = eventIdentitySchema
  .merge(eventTemplateSchema)
  .extend({
    scheduled_at: z.string().min(1, 'Scheduled date is required'),
    event_ends_at: z.string().optional(),
    tournament_league: z.number().nullable(),
  })
  .merge(discordConfigSchema)
  .merge(dotaLobbyConfigSchema)
  .merge(DraftSettingsFormSchema)
  .merge(readyCheckConfigSchema)
  .merge(signupOpenSchema)
  .merge(signupWindowSchema)
  .merge(rosterConfigSchema)
  .superRefine((values, ctx) => {
    refineLobbyPassword(values, ctx);
    refineEventEnd(values, ctx);
    refineSignupWindow(values, ctx);
  });

export type EditEventFormInput = z.infer<typeof editEventFormSchema>;

export {
  discordEventDMSchema,
  discordEventLogSchema,
  discordEventMsgSchema,
  discordEventStateSchema,
  LOG_CATEGORY_LABELS,
  LogCategory,
} from './schemas/discordState';
export type { DiscordEventState } from './schemas/discordState';

export {
  MAYBE_PLACEMENTS,
  MULTI_ROSTER_FITS,
  PRE_CULL_PROMOTIONS,
} from './rosterConfig';
export * from './signupHistorySchemas';
