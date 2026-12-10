import { z } from 'zod';
import { GameLineupSummarySchema } from '~/features/game-lineups/schemas';
import { TickEnvelopeSchema } from '~/lib/draftClock';

export const DraftTeamCaptainSchema = z.object({
  pk: z.number(), // Backend uses 'pk' not 'id'
  // ``CustomUser.username`` is null for Steam-only signups; DisplayName then
  // falls back to Discord names or `User <pk>`.
  username: z.string().nullable(),
  nickname: z.string().nullable(),
  discordNickname: z.string().nullable().optional(),
  guildNickname: z.string().nullable().optional(),
  avatar: z.string().nullable(),
  avatarUrl: z.string().nullable().optional(),
  discordId: z.string().nullable().optional(),
});

export const DraftTeamSchema = z.object({
  id: z.number(),
  tournament_team: z.number(),
  captain: DraftTeamCaptainSchema.nullable(),
  team_name: z.string(),
  members: z.array(DraftTeamCaptainSchema).optional().default([]),
  is_first_pick: z.boolean().nullable(),
  is_radiant: z.boolean().nullable(),
  reserve_time_remaining: z.number(), // milliseconds
  is_ready: z.boolean(),
  is_connected: z.boolean(),
  // Set when the game's lineup is pinned; team_name and pinned_members show
  // it. captain and members stay live for turn and permission checks.
  team_state_id: z.uuid().nullable().optional(),
  pinned_captain_id: z.number().nullable().optional(),
  pinned_member_ids: z.array(z.number()).nullable().optional(),
  pinned_members: z.array(DraftTeamCaptainSchema).nullable().optional(),
});

export const HeroDraftRoundSchema = z.object({
  id: z.number(),
  round_number: z.number(),
  action_type: z.enum(['ban', 'pick']),
  hero_id: z.number().nullable(),
  state: z.enum(['planned', 'active', 'completed']),
  grace_time_ms: z.number(),
  started_at: z.string().nullable(),
  completed_at: z.string().nullable(),
  draft_team: z.number(),
  team_name: z.string().nullable(),
});

// Mirrors draft.serializers.hero.HeroDraftSerializer.
export const HeroDraftSchema = z.object({
  pk: z.number().optional(), // Backend sends both pk and id (same value)
  id: z.number(),
  game: z.number(),
  tournament_id: z.number().nullable().optional(), // Tournament for "Return to Bracket" navigation
  organization_pk: z.number().nullable().optional(),
  league_pk: z.number().nullable().optional(),
  // Raw transport fields; configuration/compatibility validates them separately.
  draft_config: z.unknown().optional(),
  configuration_revision: z.unknown().optional(),
  configuration_error: z.unknown().optional(),
  state: z.enum([
    'waiting_for_captains',
    'rolling',
    'choosing',
    'drafting',
    'paused',
    'resuming',
    'completed',
    'abandoned',
  ]),
  roll_winner: DraftTeamSchema.nullable(), // Backend returns full DraftTeam object
  draft_teams: z.array(DraftTeamSchema),
  rounds: z.array(HeroDraftRoundSchema),
  current_round: z.number().nullable(),
  is_manual_pause: z.boolean().optional(), // True if paused manually by captain/staff
  timer_enabled: z.boolean().optional().default(true),
  created_at: z.string(),
  updated_at: z.string(),
  lineup: GameLineupSummarySchema.nullable().optional(),
});

// Tick messages carry ANCHORS (timestamps + durations), not computed
// remainders. The client uses `server_time` to derive a clock offset
// and renders countdowns locally via requestAnimationFrame.
export const HeroDraftTickSchema = TickEnvelopeSchema.extend({
  type: z.literal('herodraft_tick'),
  current_round: z.number().nullable().optional(),
  active_team_id: z.number().nullable().optional(),
  round_started_at: z.string().nullable().optional(),
  round_grace_time_ms: z.number().nullable().optional(),
  team_a_id: z.number().nullable().optional(),
  team_a_reserve_ms: z.number().nullable().optional(),
  team_b_id: z.number().nullable().optional(),
  team_b_reserve_ms: z.number().nullable().optional(),
  timer_enabled: z.boolean().optional(),
});

// Metadata schema for hero_selected events
export const HeroDraftEventMetadataSchema = z
  .object({
    hero_id: z.number().optional(),
    action_type: z.enum(['ban', 'pick']).optional(),
    round_number: z.number().optional(),
    time_elapsed_ms: z.number().optional(),
    reserve_used_ms: z.number().optional(),
  })
  .passthrough(); // Allow additional fields

export const HeroDraftEventSchema = z.object({
  type: z.literal('herodraft_event'),
  event_type: z.string(),
  // Use .nullable().optional() to accept null, undefined, or actual values
  // Backend may send null for missing fields via .get() default behavior
  event_id: z.number().nullable().optional(),
  // Backend sends full DraftTeam object via DraftTeamSerializerFull, or null
  draft_team: DraftTeamSchema.nullable().optional(),
  metadata: HeroDraftEventMetadataSchema.nullable().optional(),
  draft_state: HeroDraftSchema.nullable().optional(),
  timestamp: z.string().nullable().optional(),
});

export const InitialStateMessageSchema = z.object({
  type: z.literal('initial_state'),
  draft_state: HeroDraftSchema,
  /** Server clock at send; seeds the clock offset before the first tick. */
  server_time: z.string().optional(),
});

export const HeroDraftKickedSchema = z.object({
  type: z.literal('herodraft_kicked'),
  reason: z.string(),
});

export const PingSchema = z.object({
  type: z.literal('ping'),
});

// The chat sender payload carries no legacy `avatar` field.
export const ChatSenderSchema = DraftTeamCaptainSchema.extend({
  avatar: z.string().nullable().optional(),
});

export const ChatErrorCodeSchema = z.enum([
  'not_participant',
  'ambiguous_team',
  'empty',
  'too_long',
  'rate_limited',
  'draft_closed',
  'draft_inactive',
  'hero_unavailable',
  'not_suggested',
  'bad_request',
  'unavailable',
]);

export const ChatMessageSchema = z.object({
  id: z.uuid(),
  channel: z.enum(['team', 'all']),
  team_id: z.number().nullable(),
  kind: z.enum([
    'text',
    'suggest_pick',
    'suggest_ban',
    'unsuggest_pick',
    'unsuggest_ban',
  ]),
  hero_id: z.number().nullable(),
  body: z.string(),
  created_at: z.string(),
  sender: ChatSenderSchema,
});

export const ChatViewerSchema = z.object({
  role: z.enum(['member', 'spectator', 'ambiguous']),
  team_id: z.number().nullable(),
  can_post_team: z.boolean(),
  can_post_all: z.boolean(),
});

export const ChatHistoryMessageSchema = z.object({
  type: z.literal('chat_history'),
  viewer: ChatViewerSchema,
  messages: z.array(ChatMessageSchema),
});

export const ChatMessageWsSchema = z.object({
  type: z.literal('chat_message'),
  message: ChatMessageSchema,
});

export const ChatAckSchema = z.object({
  type: z.literal('chat_ack'),
  client_msg_id: z.string().optional(),
  id: z.uuid(),
});

export const ChatErrorSchema = z.object({
  type: z.literal('chat_error'),
  code: ChatErrorCodeSchema,
  client_msg_id: z.string().optional(),
  viewer: ChatViewerSchema.optional(),
});

// Discriminated union for all WebSocket message types
export const HeroDraftWebSocketMessageSchema = z.discriminatedUnion('type', [
  InitialStateMessageSchema,
  HeroDraftEventSchema,
  HeroDraftTickSchema,
  HeroDraftKickedSchema,
  PingSchema,
  ChatHistoryMessageSchema,
  ChatMessageWsSchema,
  ChatAckSchema,
  ChatErrorSchema,
]);
