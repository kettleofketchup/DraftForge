// GENERATED FILE - DO NOT EDIT.
// Source: backend/seasons/api_schemas.py
// Regenerate with: just py::gen-seasons-api
import { z } from 'zod';

export const CancelRequestSchema = z
  .object({ reason: z.string().min(1).max(500) })
  .strict();
export type CancelRequest = z.infer<typeof CancelRequestSchema>;

export const DivisionAssignSchema = z
  .object({ division_id: z.number().int().gte(1) })
  .strict();
export type DivisionAssign = z.infer<typeof DivisionAssignSchema>;

export const DivisionCreateSchema = z
  .object({
    name: z.string().min(1).max(64),
    order: z.union([z.number().int().gte(0).lte(1000), z.null()]),
    team_mmr_total_cap: z.union([
      z.number().int().gte(1).lte(500000),
      z.null(),
    ]),
    player_mmr_cap: z.union([z.number().int().gte(1).lte(20000), z.null()]),
  })
  .strict();
export type DivisionCreate = z.infer<typeof DivisionCreateSchema>;

export const DivisionOutSchema = z
  .object({
    pk: z.number().int(),
    name: z.string(),
    order: z.number().int(),
    is_default: z.boolean(),
    team_mmr_total_cap: z.union([z.number().int(), z.null()]),
    player_mmr_cap: z.union([z.number().int(), z.null()]),
  })
  .strict();
export type DivisionOut = z.infer<typeof DivisionOutSchema>;

export const DivisionUpdateSchema = z
  .object({
    name: z.union([z.string().min(1).max(64), z.null()]),
    order: z.union([z.number().int().gte(0).lte(1000), z.null()]),
    team_mmr_total_cap: z.union([
      z.number().int().gte(1).lte(500000),
      z.null(),
    ]),
    player_mmr_cap: z.union([z.number().int().gte(1).lte(20000), z.null()]),
  })
  .strict();
export type DivisionUpdate = z.infer<typeof DivisionUpdateSchema>;

export const EligibleUserOutSchema = z
  .object({
    pk: z.number().int(),
    username: z.string(),
    nickname: z.union([z.string(), z.null()]),
    avatar: z.union([z.string(), z.null()]),
    avatarUrl: z.union([z.string(), z.null()]),
    discordId: z.union([z.string(), z.null()]),
    discordNickname: z.union([z.string(), z.null()]),
    league_mmr: z.union([z.number().int(), z.null()]),
  })
  .strict();
export type EligibleUserOut = z.infer<typeof EligibleUserOutSchema>;

export const EligibleUsersOutSchema = z
  .object({
    mode: z.enum(['search', 'exact']),
    results: z.array(EligibleUserOutSchema),
  })
  .strict();
export type EligibleUsersOut = z.infer<typeof EligibleUsersOutSchema>;

export const GameOutSchema = z
  .object({
    number: z.number().int(),
    winner_id: z.number().int(),
    steam_match_id: z.union([z.number().int(), z.null()]),
  })
  .strict();
export type GameOut = z.infer<typeof GameOutSchema>;

export const LeagueSeasonsViewerSchema = z
  .object({ can_manage: z.boolean() })
  .strict();
export type LeagueSeasonsViewer = z.infer<typeof LeagueSeasonsViewerSchema>;

export const MatchViewerOutSchema = z
  .object({
    can_staff: z.boolean(),
    can_report: z.boolean(),
    can_respond: z.boolean(),
    can_propose_reschedule: z.boolean(),
    can_respond_reschedule: z.boolean(),
    can_withdraw_reschedule: z.boolean(),
  })
  .strict();
export type MatchViewerOut = z.infer<typeof MatchViewerOutSchema>;

export const MemberAddSchema = z
  .object({
    user_id: z.union([z.number().int().gte(1), z.null()]),
    discord_username: z.union([z.string().min(1).max(32), z.null()]),
    role: z.enum(['player', 'substitute']),
    override_mmr_cap: z.boolean(),
  })
  .strict();
export type MemberAdd = z.infer<typeof MemberAddSchema>;

export const MemberRefSchema = z
  .object({
    user_id: z.union([z.number().int().gte(1), z.null()]),
    discord_username: z.union([z.string().min(1).max(32), z.null()]),
  })
  .strict();
export type MemberRef = z.infer<typeof MemberRefSchema>;

export const MemberRefWithRoleSchema = z
  .object({
    user_id: z.union([z.number().int().gte(1), z.null()]),
    discord_username: z.union([z.string().min(1).max(32), z.null()]),
    role: z.enum(['player', 'substitute']),
  })
  .strict();
export type MemberRefWithRole = z.infer<typeof MemberRefWithRoleSchema>;

export const MemberRoleChangeSchema = z
  .object({
    role: z.enum(['player', 'substitute']),
    override_mmr_cap: z.boolean(),
  })
  .strict();
export type MemberRoleChange = z.infer<typeof MemberRoleChangeSchema>;

export const MessageConfigSchema = z
  .object({
    key: z.enum([
      'season.team_approved',
      'season.team_rejected',
      'season.result_review',
      'season.reschedule_proposed',
      'season.reschedule_declined',
      'season.match_time_changed',
      'season.roster_added',
      'season.roster_removed',
      'season.match_reminder',
      'season.registration_open',
      'season.round_posted',
      'season.results_posted',
      'season.bracket_posted',
      'season.champion_posted',
    ]),
    enabled: z.boolean(),
    custom_text: z.string().max(500),
    recipients: z.union([z.enum(['captains', 'roster']), z.null()]),
    lead_minutes: z.union([
      z.array(z.number().int().multipleOf(5).gte(15).lte(10080)).min(1).max(3),
      z.null(),
    ]),
    delivery: z.union([z.enum(['dm', 'channel', 'both']), z.null()]),
    channel_id: z.union([
      z.string().regex(new RegExp('^[0-9]{17,20}$')),
      z.null(),
    ]),
    mention_role_id: z.union([
      z.string().regex(new RegExp('^[0-9]{17,20}$')),
      z.null(),
    ]),
  })
  .strict();
export type MessageConfig = z.infer<typeof MessageConfigSchema>;

export const MmrCapViolationOutSchema = z
  .object({
    cap_kind: z.enum(['team_total', 'player_max']),
    limit: z.number().int(),
    actual: z.union([z.number().int(), z.null()]),
    member_user_id: z.union([z.number().int(), z.null()]),
  })
  .strict();
export type MmrCapViolationOut = z.infer<typeof MmrCapViolationOutSchema>;

export const MyNotificationsBodySchema = z
  .object({ updates_muted: z.boolean() })
  .strict();
export type MyNotificationsBody = z.infer<typeof MyNotificationsBodySchema>;

export const MyNotificationsOutSchema = z
  .object({
    updates_muted: z.boolean(),
    can_mute: z.boolean(),
    always_sent: z.array(z.string()),
  })
  .strict();
export type MyNotificationsOut = z.infer<typeof MyNotificationsOutSchema>;

export const NoticeProblemSchema = z
  .object({
    message_key: z.enum([
      'season.team_approved',
      'season.team_rejected',
      'season.result_review',
      'season.reschedule_proposed',
      'season.reschedule_declined',
      'season.match_time_changed',
      'season.roster_added',
      'season.roster_removed',
      'season.match_reminder',
      'season.registration_open',
      'season.round_posted',
      'season.results_posted',
      'season.bracket_posted',
      'season.champion_posted',
    ]),
    reason: z.enum(['failed', 'uncertain']),
    at: z.string().datetime({ offset: true }),
  })
  .strict();
export type NoticeProblem = z.infer<typeof NoticeProblemSchema>;

export const NotificationCatalogItemSchema = z
  .object({
    key: z.enum([
      'season.team_approved',
      'season.team_rejected',
      'season.result_review',
      'season.reschedule_proposed',
      'season.reschedule_declined',
      'season.match_time_changed',
      'season.roster_added',
      'season.roster_removed',
      'season.match_reminder',
      'season.registration_open',
      'season.round_posted',
      'season.results_posted',
      'season.bracket_posted',
      'season.champion_posted',
    ]),
    label: z.string(),
    description: z.string(),
    group: z.enum(['season_actions', 'season_updates', 'season_posts']),
    mutable: z.boolean(),
    options: z.array(
      z.enum([
        'recipients',
        'delivery',
        'channel',
        'role',
        'lead_minutes',
        'text',
      ]),
    ),
    placeholders: z.array(z.string()),
  })
  .strict();
export type NotificationCatalogItem = z.infer<
  typeof NotificationCatalogItemSchema
>;

export const NotificationConfigSchema = z
  .object({
    schema_version: z.literal(1),
    enabled: z.boolean(),
    channel_id: z.union([
      z.string().regex(new RegExp('^[0-9]{17,20}$')),
      z.null(),
    ]),
    messages: z.array(MessageConfigSchema).optional(),
  })
  .strict();
export type NotificationConfig = z.infer<typeof NotificationConfigSchema>;

export const NotificationOptionsOutSchema = z
  .object({
    catalog: z.array(NotificationCatalogItemSchema),
    defaults: NotificationConfigSchema,
    discord_linked: z.boolean(),
  })
  .strict();
export type NotificationOptionsOut = z.infer<
  typeof NotificationOptionsOutSchema
>;

export const PendingRescheduleSchema = z
  .object({
    pk: z.number().int(),
    proposed_at: z.string().datetime({ offset: true }),
    proposed_by_team_id: z.number().int(),
  })
  .strict();
export type PendingReschedule = z.infer<typeof PendingRescheduleSchema>;

export const ProposalOutSchema = z
  .object({
    pk: z.number().int(),
    match_id: z.number().int(),
    proposed_at: z.string().datetime({ offset: true }),
    proposed_by_team_id: z.number().int(),
    status: z.enum([
      'pending',
      'accepted',
      'declined',
      'withdrawn',
      'superseded',
    ]),
    created_at: z.string().datetime({ offset: true }),
    responded_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  })
  .strict();
export type ProposalOut = z.infer<typeof ProposalOutSchema>;

export const ReportResponseRequestSchema = z
  .object({ agree: z.boolean(), reason: z.string().max(500) })
  .strict();
export type ReportResponseRequest = z.infer<typeof ReportResponseRequestSchema>;

export const ReportedGameSchema = z
  .object({
    winner_team_id: z.number().int().gte(1),
    steam_match_id: z.union([
      z.number().int().gte(1).lte(9223372036854776000),
      z.null(),
    ]),
  })
  .strict();
export type ReportedGame = z.infer<typeof ReportedGameSchema>;

export const ReportRequestSchema = z
  .object({ games: z.array(ReportedGameSchema).min(1).max(7) })
  .strict();
export type ReportRequest = z.infer<typeof ReportRequestSchema>;

export const RescheduleRequestSchema = z
  .object({ proposed_at: z.string().datetime({ offset: true }) })
  .strict();
export type RescheduleRequest = z.infer<typeof RescheduleRequestSchema>;

export const RescheduleRespondSchema = z
  .object({ accept: z.boolean() })
  .strict();
export type RescheduleRespond = z.infer<typeof RescheduleRespondSchema>;

export const ResultRequestSchema = z
  .object({
    games: z.array(ReportedGameSchema).max(7).optional(),
    forfeit_by: z.union([z.number().int().gte(1), z.null()]),
    double_forfeit: z.boolean(),
  })
  .strict();
export type ResultRequest = z.infer<typeof ResultRequestSchema>;

export const SaveAsTemplateSchema = z
  .object({
    name: z.string().min(1).max(64),
    description: z.string().max(500),
    is_default: z.boolean(),
    notifications_enabled: z.boolean(),
  })
  .strict();
export type SaveAsTemplate = z.infer<typeof SaveAsTemplateSchema>;

export const ScheduleGenerateSchema = z
  .object({ round: z.union([z.number().int().gte(1).lte(64), z.null()]) })
  .strict();
export type ScheduleGenerate = z.infer<typeof ScheduleGenerateSchema>;

export const ScheduleSetSchema = z
  .object({ scheduled_at: z.string().datetime({ offset: true }) })
  .strict();
export type ScheduleSet = z.infer<typeof ScheduleSetSchema>;

export const SeasonCreateSchema = z
  .object({
    roster_min: z.number().int().gte(1).lte(50),
    roster_max: z.number().int().gte(1).lte(50),
    team_mmr_total_cap: z.union([
      z.number().int().gte(1).lte(500000),
      z.null(),
    ]),
    player_mmr_cap: z.union([z.number().int().gte(1).lte(20000), z.null()]),
    format: z.enum(['single_round_robin', 'double_round_robin', 'swiss']),
    swiss_rounds: z.union([z.number().int().gte(1).lte(31), z.null()]),
    match_best_of: z.union([z.literal(1), z.literal(2), z.literal(3)]),
    points_model: z.enum(['game_points', 'three_one_zero']),
    tiebreakers: z.union([
      z
        .array(
          z.enum([
            'head_to_head',
            'game_diff',
            'game_wins',
            'buchholz_or_sb',
            'coin_flip_seed',
          ]),
        )
        .min(1)
        .max(5),
      z.null(),
    ]),
    match_weekday: z.number().int().gte(0).lte(6),
    match_time: z.string().time(),
    timezone: z.union([z.string().max(50), z.null()]),
    reschedule_window_days: z.number().int().gte(0).lte(14),
    playoff_size: z.union([
      z.literal(0),
      z.literal(2),
      z.literal(4),
      z.literal(8),
    ]),
    playoff_best_of: z.union([z.literal(1), z.literal(3), z.literal(5)]),
    template_id: z.union([z.number().int().gte(1), z.null()]),
    name: z.string().max(100),
    description: z.string().max(10000),
    registration_opens_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    registration_closes_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    roster_lock_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    season_starts_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
  })
  .strict();
export type SeasonCreate = z.infer<typeof SeasonCreateSchema>;

export const SeasonErrorOutSchema = z
  .object({
    detail: z.string(),
    code: z.string(),
    mmr_cap: z.union([MmrCapViolationOutSchema, z.null()]),
  })
  .strict();
export type SeasonErrorOut = z.infer<typeof SeasonErrorOutSchema>;

export const SeasonNotificationsOutSchema = z
  .object({
    config: NotificationConfigSchema,
    problems: z.array(NoticeProblemSchema),
  })
  .strict();
export type SeasonNotificationsOut = z.infer<
  typeof SeasonNotificationsOutSchema
>;

export const SeasonSettingsBodySchema = z
  .object({ enabled: z.boolean() })
  .strict();
export type SeasonSettingsBody = z.infer<typeof SeasonSettingsBodySchema>;

export const SeasonSettingsOutSchema = z
  .object({ enabled: z.boolean() })
  .strict();
export type SeasonSettingsOut = z.infer<typeof SeasonSettingsOutSchema>;

export const SeasonTemplateOutSchema = z
  .object({
    roster_min: z.number().int(),
    roster_max: z.number().int(),
    team_mmr_total_cap: z.union([z.number().int(), z.null()]),
    player_mmr_cap: z.union([z.number().int(), z.null()]),
    format: z.enum(['single_round_robin', 'double_round_robin', 'swiss']),
    swiss_rounds: z.union([z.number().int(), z.null()]),
    match_best_of: z.union([z.literal(1), z.literal(2), z.literal(3)]),
    points_model: z.enum(['game_points', 'three_one_zero']),
    tiebreakers: z.array(
      z.enum([
        'head_to_head',
        'game_diff',
        'game_wins',
        'buchholz_or_sb',
        'coin_flip_seed',
      ]),
    ),
    match_weekday: z.number().int(),
    match_time: z.string().time(),
    timezone: z.string(),
    reschedule_window_days: z.number().int(),
    playoff_size: z.union([
      z.literal(0),
      z.literal(2),
      z.literal(4),
      z.literal(8),
    ]),
    playoff_best_of: z.union([z.literal(1), z.literal(3), z.literal(5)]),
    pk: z.number().int(),
    league_id: z.number().int(),
    name: z.string(),
    description: z.string(),
    is_default: z.boolean(),
    notifications: NotificationConfigSchema,
    created_at: z.string().datetime({ offset: true }),
    updated_at: z.string().datetime({ offset: true }),
  })
  .strict();
export type SeasonTemplateOut = z.infer<typeof SeasonTemplateOutSchema>;

export const SeasonTemplateListOutSchema = z
  .object({ results: z.array(SeasonTemplateOutSchema) })
  .strict();
export type SeasonTemplateListOut = z.infer<typeof SeasonTemplateListOutSchema>;

export const SeasonTemplateWriteSchema = z
  .object({
    roster_min: z.number().int().gte(1).lte(50),
    roster_max: z.number().int().gte(1).lte(50),
    team_mmr_total_cap: z.union([
      z.number().int().gte(1).lte(500000),
      z.null(),
    ]),
    player_mmr_cap: z.union([z.number().int().gte(1).lte(20000), z.null()]),
    format: z.enum(['single_round_robin', 'double_round_robin', 'swiss']),
    swiss_rounds: z.union([z.number().int().gte(1).lte(31), z.null()]),
    match_best_of: z.union([z.literal(1), z.literal(2), z.literal(3)]),
    points_model: z.enum(['game_points', 'three_one_zero']),
    tiebreakers: z.union([
      z
        .array(
          z.enum([
            'head_to_head',
            'game_diff',
            'game_wins',
            'buchholz_or_sb',
            'coin_flip_seed',
          ]),
        )
        .min(1)
        .max(5),
      z.null(),
    ]),
    match_weekday: z.number().int().gte(0).lte(6),
    match_time: z.string().time(),
    timezone: z.union([z.string().max(50), z.null()]),
    reschedule_window_days: z.number().int().gte(0).lte(14),
    playoff_size: z.union([
      z.literal(0),
      z.literal(2),
      z.literal(4),
      z.literal(8),
    ]),
    playoff_best_of: z.union([z.literal(1), z.literal(3), z.literal(5)]),
    name: z.string().min(1).max(64),
    description: z.string().max(500),
    is_default: z.boolean(),
    notifications: z.union([NotificationConfigSchema, z.null()]),
  })
  .strict();
export type SeasonTemplateWrite = z.infer<typeof SeasonTemplateWriteSchema>;

export const SeasonUpdateSchema = z
  .object({
    name: z.union([z.string().max(100), z.null()]),
    description: z.union([z.string().max(10000), z.null()]),
    registration_opens_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    registration_closes_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    roster_lock_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    season_starts_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    roster_min: z.union([z.number().int().gte(1).lte(50), z.null()]),
    roster_max: z.union([z.number().int().gte(1).lte(50), z.null()]),
    team_mmr_total_cap: z.union([
      z.number().int().gte(1).lte(500000),
      z.null(),
    ]),
    player_mmr_cap: z.union([z.number().int().gte(1).lte(20000), z.null()]),
    format: z.union([
      z.enum(['single_round_robin', 'double_round_robin', 'swiss']),
      z.null(),
    ]),
    swiss_rounds: z.union([z.number().int().gte(1).lte(31), z.null()]),
    match_best_of: z.union([
      z.union([z.literal(1), z.literal(2), z.literal(3)]),
      z.null(),
    ]),
    points_model: z.union([
      z.enum(['game_points', 'three_one_zero']),
      z.null(),
    ]),
    tiebreakers: z.union([
      z
        .array(
          z.enum([
            'head_to_head',
            'game_diff',
            'game_wins',
            'buchholz_or_sb',
            'coin_flip_seed',
          ]),
        )
        .min(1)
        .max(5),
      z.null(),
    ]),
    match_weekday: z.union([z.number().int().gte(0).lte(6), z.null()]),
    match_time: z.union([z.string().time(), z.null()]),
    timezone: z.union([z.string().max(50), z.null()]),
    reschedule_window_days: z.union([
      z.number().int().gte(0).lte(14),
      z.null(),
    ]),
    playoff_size: z.union([
      z.union([z.literal(0), z.literal(2), z.literal(4), z.literal(8)]),
      z.null(),
    ]),
    playoff_best_of: z.union([
      z.union([z.literal(1), z.literal(3), z.literal(5)]),
      z.null(),
    ]),
  })
  .strict();
export type SeasonUpdate = z.infer<typeof SeasonUpdateSchema>;

export const TeamDecisionSchema = z
  .object({
    status: z.enum(['approved', 'rejected']),
    reason: z.string().max(500),
    division_id: z.union([z.number().int().gte(1), z.null()]),
    override_mmr_cap: z.boolean(),
  })
  .strict();
export type TeamDecision = z.infer<typeof TeamDecisionSchema>;

export const TeamRegistrationSchema = z
  .object({
    name: z.string().min(1).max(64),
    members: z.array(MemberRefWithRoleSchema).max(50).optional(),
  })
  .strict();
export type TeamRegistration = z.infer<typeof TeamRegistrationSchema>;

export const TeamRenameSchema = z
  .object({
    name: z.union([z.string().min(1).max(64), z.null()]),
    captain_user_id: z.union([z.number().int().gte(1), z.null()]),
  })
  .strict();
export type TeamRename = z.infer<typeof TeamRenameSchema>;

export const TeamSlimOutSchema = z
  .object({
    pk: z.number().int(),
    name: z.string(),
    status: z.enum(['pending', 'approved', 'rejected', 'withdrawn']),
  })
  .strict();
export type TeamSlimOut = z.infer<typeof TeamSlimOutSchema>;

export const SeasonListItemSchema = z
  .object({
    pk: z.number().int(),
    number: z.number().int(),
    name: z.string(),
    status: z.enum([
      'draft',
      'registration_open',
      'registration_closed',
      'regular_season',
      'playoffs',
      'completed',
      'cancelled',
    ]),
    registration_closes_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    season_starts_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    format: z.enum(['single_round_robin', 'double_round_robin', 'swiss']),
    team_count: z.number().int(),
    current_round: z.union([z.number().int(), z.null()]),
    total_regular_rounds: z.union([z.number().int(), z.null()]),
    viewer_can_register: z.boolean(),
    champion: z.union([TeamSlimOutSchema, z.null()]),
  })
  .strict();
export type SeasonListItem = z.infer<typeof SeasonListItemSchema>;

export const SeasonListOutSchema = z
  .object({
    viewer: LeagueSeasonsViewerSchema,
    results: z.array(SeasonListItemSchema),
  })
  .strict();
export type SeasonListOut = z.infer<typeof SeasonListOutSchema>;

export const SeasonMatchOutSchema = z
  .object({
    pk: z.number().int(),
    stage: z.enum(['regular', 'playoff']),
    round: z.number().int(),
    position: z.number().int(),
    division_id: z.number().int(),
    best_of: z.number().int(),
    team_a: z.union([TeamSlimOutSchema, z.null()]),
    team_b: z.union([TeamSlimOutSchema, z.null()]),
    scheduled_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    default_slot_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    status: z.enum([
      'scheduled',
      'reported',
      'completed',
      'forfeit',
      'cancelled',
    ]),
    team_a_wins: z.number().int(),
    team_b_wins: z.number().int(),
    winner_id: z.union([z.number().int(), z.null()]),
    forfeit_by_id: z.union([z.number().int(), z.null()]),
    double_forfeit: z.boolean(),
    games: z.array(GameOutSchema),
    reported_games: z.union([z.array(ReportedGameSchema), z.null()]),
    pending_reschedule: z.union([PendingRescheduleSchema, z.null()]),
    reported_by_team_id: z.union([z.number().int(), z.null()]),
    report_response: z.union([
      z.enum(['', 'acknowledged', 'disputed']),
      z.null(),
    ]),
    report_dispute_reason: z.union([z.string(), z.null()]),
    viewer: MatchViewerOutSchema,
  })
  .strict();
export type SeasonMatchOut = z.infer<typeof SeasonMatchOutSchema>;

export const StandingsRowOutSchema = z
  .object({
    rank: z.number().int(),
    team: TeamSlimOutSchema,
    withdrawn: z.boolean(),
    played: z.number().int(),
    wins: z.number().int(),
    draws: z.number().int(),
    losses: z.number().int(),
    game_wins: z.number().int(),
    game_losses: z.number().int(),
    game_diff: z.number().int(),
    points: z.number().int(),
    byes: z.number().int(),
    tiebreak: z.record(z.string(), z.number()),
  })
  .strict();
export type StandingsRowOut = z.infer<typeof StandingsRowOutSchema>;

export const StandingsDivisionOutSchema = z
  .object({
    division_id: z.number().int(),
    rows: z.array(StandingsRowOutSchema),
  })
  .strict();
export type StandingsDivisionOut = z.infer<typeof StandingsDivisionOutSchema>;

export const StandingsOutSchema = z
  .object({ divisions: z.array(StandingsDivisionOutSchema) })
  .strict();
export type StandingsOut = z.infer<typeof StandingsOutSchema>;

export const TransitionRequestSchema = z
  .object({
    to: z.enum([
      'draft',
      'registration_open',
      'registration_closed',
      'regular_season',
      'playoffs',
      'completed',
      'cancelled',
    ]),
  })
  .strict();
export type TransitionRequest = z.infer<typeof TransitionRequestSchema>;

export const UserSlimOutSchema = z
  .object({
    pk: z.number().int(),
    username: z.string(),
    nickname: z.union([z.string(), z.null()]),
    avatar: z.union([z.string(), z.null()]),
    avatarUrl: z.union([z.string(), z.null()]),
    discordId: z.union([z.string(), z.null()]),
    discordNickname: z.union([z.string(), z.null()]),
  })
  .strict();
export type UserSlimOut = z.infer<typeof UserSlimOutSchema>;

export const MemberOutSchema = z
  .object({
    user: z.union([UserSlimOutSchema, z.null()]),
    role: z.enum(['player', 'substitute']),
    league_mmr: z.union([z.number().int(), z.null()]),
    is_league_member: z.union([z.boolean(), z.null()]),
  })
  .strict();
export type MemberOut = z.infer<typeof MemberOutSchema>;

export const SeasonTeamOutSchema = z
  .object({
    pk: z.number().int(),
    name: z.string(),
    status: z.enum(['pending', 'approved', 'rejected', 'withdrawn']),
    status_reason: z.string(),
    division_id: z.union([z.number().int(), z.null()]),
    seed: z.union([z.number().int(), z.null()]),
    captain: z.union([UserSlimOutSchema, z.null()]),
    members: z.union([z.array(MemberOutSchema), z.null()]),
    team_mmr_total_cap: z.union([z.number().int(), z.null()]),
    player_mmr_cap: z.union([z.number().int(), z.null()]),
    total_mmr: z.union([z.number().int(), z.null()]),
    average_mmr: z.union([z.number().int(), z.null()]),
    max_member_mmr: z.union([z.number().int(), z.null()]),
    mmr_unknown_count: z.union([z.number().int(), z.null()]),
    registered_at: z.string().datetime({ offset: true }),
  })
  .strict();
export type SeasonTeamOut = z.infer<typeof SeasonTeamOutSchema>;

export const ViewerBlockSchema = z
  .object({
    pk: z.union([z.number().int(), z.null()]),
    can_manage: z.boolean(),
    can_staff: z.boolean(),
    team_id: z.union([z.number().int(), z.null()]),
    is_captain: z.boolean(),
    can_register: z.boolean(),
    roster_locked: z.boolean(),
  })
  .strict();
export type ViewerBlock = z.infer<typeof ViewerBlockSchema>;

export const SeasonDetailSchema = z
  .object({
    roster_min: z.number().int(),
    roster_max: z.number().int(),
    team_mmr_total_cap: z.union([z.number().int(), z.null()]),
    player_mmr_cap: z.union([z.number().int(), z.null()]),
    format: z.enum(['single_round_robin', 'double_round_robin', 'swiss']),
    swiss_rounds: z.union([z.number().int(), z.null()]),
    match_best_of: z.union([z.literal(1), z.literal(2), z.literal(3)]),
    points_model: z.enum(['game_points', 'three_one_zero']),
    tiebreakers: z.array(
      z.enum([
        'head_to_head',
        'game_diff',
        'game_wins',
        'buchholz_or_sb',
        'coin_flip_seed',
      ]),
    ),
    match_weekday: z.number().int(),
    match_time: z.string().time(),
    timezone: z.string(),
    reschedule_window_days: z.number().int(),
    playoff_size: z.union([
      z.literal(0),
      z.literal(2),
      z.literal(4),
      z.literal(8),
    ]),
    playoff_best_of: z.union([z.literal(1), z.literal(3), z.literal(5)]),
    pk: z.number().int(),
    league_id: z.number().int(),
    number: z.number().int(),
    name: z.string(),
    description: z.string(),
    status: z.enum([
      'draft',
      'registration_open',
      'registration_closed',
      'regular_season',
      'playoffs',
      'completed',
      'cancelled',
    ]),
    registration_opens_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    registration_closes_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    roster_lock_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    season_starts_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    divisions: z.array(DivisionOutSchema),
    team_count: z.number().int(),
    current_round: z.union([z.number().int(), z.null()]),
    viewer: ViewerBlockSchema,
  })
  .strict();
export type SeasonDetail = z.infer<typeof SeasonDetailSchema>;

export const SeasonApiSchema = z
  .object({
    settings_body: SeasonSettingsBodySchema,
    settings: SeasonSettingsOutSchema,
    season_create: SeasonCreateSchema,
    season_update: SeasonUpdateSchema,
    transition_request: TransitionRequestSchema,
    division_create: DivisionCreateSchema,
    division_update: DivisionUpdateSchema,
    division: DivisionOutSchema,
    season_detail: SeasonDetailSchema,
    season_list: SeasonListOutSchema,
    template_write: SeasonTemplateWriteSchema,
    save_as_template: SaveAsTemplateSchema,
    template_list: SeasonTemplateListOutSchema,
    notification_options: NotificationOptionsOutSchema,
    season_notifications: SeasonNotificationsOutSchema,
    my_notifications_body: MyNotificationsBodySchema,
    my_notifications: MyNotificationsOutSchema,
    member_ref: MemberRefSchema,
    team_registration: TeamRegistrationSchema,
    member_add: MemberAddSchema,
    member_role_change: MemberRoleChangeSchema,
    team_rename: TeamRenameSchema,
    team_decision: TeamDecisionSchema,
    division_assign: DivisionAssignSchema,
    season_team: SeasonTeamOutSchema,
    eligible_users: EligibleUsersOutSchema,
    schedule_generate: ScheduleGenerateSchema,
    season_match: SeasonMatchOutSchema,
    report_request: ReportRequestSchema,
    report_response_request: ReportResponseRequestSchema,
    result_request: ResultRequestSchema,
    cancel_request: CancelRequestSchema,
    reschedule_request: RescheduleRequestSchema,
    reschedule_respond: RescheduleRespondSchema,
    schedule_set: ScheduleSetSchema,
    proposal: ProposalOutSchema,
    standings: StandingsOutSchema,
    error: SeasonErrorOutSchema,
  })
  .strict();
export type SeasonApi = z.infer<typeof SeasonApiSchema>;
