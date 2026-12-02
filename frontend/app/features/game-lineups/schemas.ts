import { z } from 'zod';
import {
  TeamStateEnvelopeSchema,
  TeamStatePeopleSchema,
} from '~/features/team-states/schemas';

const Id = z.number().int().positive();
const Timestamp = z.iso.datetime({ offset: true });
const Side = z.enum(['radiant', 'dire']);

// backend/tournament/models/game.py LineupStatus
export const LINEUP_STATUSES = [
  'live_preview',
  'locked',
  'unknown_pre_rollout',
  'no_complete_lineup',
] as const;

// backend/tournament/models/game_lineup.py LineupKind
export const LINEUP_KINDS = [
  'explicit_lock',
  'lobby_lock',
  'automatic_start',
  'unplayed_result',
  'correction',
  'bracket_save',
] as const;
export type LineupKind = (typeof LINEUP_KINDS)[number];

// backend/tournament/serializers/game_lineup.py _side
export const LineupSideSchema = z.object({
  state_id: z.uuid(),
  team_identity_id: Id,
  name: z.string(),
  captain_id: Id.nullable(),
});
export type LineupSide = z.infer<typeof LineupSideSchema>;

// lineup_summary: the `lineup` block on game, bracket and hero draft payloads
export const GameLineupSummarySchema = z.object({
  status: z.enum(LINEUP_STATUSES),
  version: z.number().int().min(0),
  active_revision_id: z.uuid().nullable(),
  kind: z.enum(LINEUP_KINDS).nullable(),
  recorded_at: Timestamp.nullable(),
  available: z.boolean(),
  radiant: LineupSideSchema.nullable(),
  dire: LineupSideSchema.nullable(),
  winner_side: Side.nullable(),
});
export type GameLineupSummary = z.infer<typeof GameLineupSummarySchema>;

// live_team_ids: the team IDs that progression and editing act on
export const LiveTeamIdsSchema = z.object({
  radiant: Id.nullable(),
  dire: Id.nullable(),
  winning: Id.nullable(),
});
export type LiveTeamIds = z.infer<typeof LiveTeamIdsSchema>;

// revision_envelope; actor_id and reason are sent only to recorded-scope staff
export const LineupRevisionSchema = z.object({
  id: z.uuid(),
  game_id: Id,
  version: z.number().int().min(1),
  kind: z.enum(LINEUP_KINDS),
  recorded_at: Timestamp,
  scope: z.object({
    organization_id: Id.nullable(),
    league_id: Id.nullable(),
    tournament_id: Id.nullable(),
  }),
  previous_revision_id: z.uuid().nullable(),
  previous_revision_unavailable: z.boolean(),
  radiant_team_identity_id: Id,
  dire_team_identity_id: Id,
  radiant_state_id: z.uuid().nullable(),
  dire_state_id: z.uuid().nullable(),
  actor_id: Id.nullable().optional(),
  reason: z.string().optional(),
});
export type LineupRevision = z.infer<typeof LineupRevisionSchema>;

const ActiveFields = {
  game_id: Id,
  states: z.record(z.uuid(), TeamStateEnvelopeSchema),
  people: TeamStatePeopleSchema,
  active_revision_id: z.uuid().nullable(),
  active_version: z.number().int().min(1).nullable(),
};

// GET /api/game/<id>/lineup/history/
export const LineupHistoryPageSchema = z.object({
  ...ActiveFields,
  revisions: z.array(LineupRevisionSchema),
  next_cursor: z.string().nullable(),
});
export type LineupHistoryPage = z.infer<typeof LineupHistoryPageSchema>;

// GET /api/game/<id>/lineup/revisions/<uuid>/
export const LineupRevisionDetailSchema = z.object({
  ...ActiveFields,
  revision: LineupRevisionSchema,
});
export type LineupRevisionDetail = z.infer<typeof LineupRevisionDetailSchema>;

export interface CorrectLineupBody {
  expected_version: number;
  reason: string;
  radiant_team_id?: number | null;
  dire_team_id?: number | null;
}
