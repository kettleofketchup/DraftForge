import { z } from 'zod';
import { UserSchema } from '~/components/user/schemas';
import {
  GameLineupSummarySchema,
  LiveTeamIdsSchema,
} from '~/features/game-lineups/schemas';

// Lightweight org schema nested in league detail and tournament payloads
export const LeagueOrganizationSchema = z.object({
  pk: z.number(),
  name: z.string(),
  logo: z.string().optional(),
  league_count: z.number().optional(),
  users_count: z.number().optional(),
  created_at: z.string().optional(),
});

export const LeagueSchema = z.object({
  pk: z.number().optional(),
  organization: LeagueOrganizationSchema.nullable().optional(),
  organization_id: z.number().optional(),
  organization_name: z.string().nullable().optional(), // Backwards compatibility
  steam_league_id: z.number().nullable().optional(),
  name: z.string().min(1, 'Name is required').max(255),
  description: z.string().optional().default(''),
  rules: z.string().optional().default(''),
  prize_pool: z.string().optional().default(''),
  timezone: z.string().optional().default('America/New_York'), // Default to US East
  admin_ids: z.array(z.number()).optional(),
  staff_ids: z.array(z.number()).optional(),
  tournament_count: z.number().optional(),
  users_count: z.number().optional(),
  can_view_members: z.boolean().optional(), // per-viewer, detail endpoint only
  members_viewer_pk: z.number().nullable().optional(),
  last_synced: z.string().nullable().optional(),
  seasons_enabled: z.boolean().default(false), // detail endpoint only
  created_at: z.string().optional(),
  updated_at: z.string().optional(),
});

export const CreateLeagueSchema = z.object({
  organization_id: z.number().min(1, 'Organization is required'),
  steam_league_id: z.number().min(1).nullable().optional(),
  name: z.string().min(1, 'Name is required').max(255),
  description: z.string().max(10000),
  rules: z.string().max(50000),
});

// Extended schema that includes nested user objects (returned by API)
export const LeagueWithUsersSchema = LeagueSchema.extend({
  admins: z.array(UserSchema).optional(),
  staff: z.array(UserSchema).optional(),
});

// backend/org/serializers.py OrganizationsSerializer, nested in LeaguesSerializer
export const LeagueListOrganizationSchema = z.object({
  pk: z.number(),
  name: z.string(),
  logo: z.string(),
  league_count: z.number().optional(),
  users_count: z.number().optional(),
  created_at: z.string(),
});

// backend/league/serializers.py LeaguesSerializer (LeagueView list action)
export const LeagueListItemSchema = z.object({
  pk: z.number(),
  organization: LeagueListOrganizationSchema.nullable(),
  organization_name: z.string().nullable(),
  steam_league_id: z.number().nullable(),
  name: z.string(),
  tournament_count: z.number(),
  users_count: z.number(),
  admin_ids: z.array(z.number()),
  staff_ids: z.array(z.number()),
});

export type LeagueType = z.infer<typeof LeagueWithUsersSchema>;
export type CreateLeagueInput = z.infer<typeof CreateLeagueSchema>;
export type LeagueListItem = z.infer<typeof LeagueListItemSchema>;
export type LeaguesType = LeagueListItem[];

// LeagueMatch schema - uses gameid to link to Steam matches
export const LeagueMatchSchema = z.object({
  pk: z.number(),
  tournament_pk: z.number().nullable(),
  tournament_name: z.string().nullable(),
  round: z.number().nullable(),
  date_played: z.string().nullable(),
  radiant_team: z.number().nullable(),
  dire_team: z.number().nullable(),
  radiant_team_name: z.string().nullable(),
  dire_team_name: z.string().nullable(),
  radiant_captain: UserSchema.nullable(),
  dire_captain: UserSchema.nullable(),
  winning_team: z.number().nullable(),
  gameid: z.number().nullable(),
  lineup: GameLineupSummarySchema.optional(),
  live_team_ids: LiveTeamIdsSchema.optional(),
});

export type LeagueMatchType = z.infer<typeof LeagueMatchSchema>;

// Edit league schema — adds steam_league_id; CreateLeagueSchema places it first,
// so we match that for muscle-memory consistency on the field-validation order
// (rendering order is set in EditLeagueModal.tsx).
export const EditLeagueSchema = z.object({
  steam_league_id: z.number().min(1).nullable().optional(),
  name: z.string().min(1, 'League name is required').max(255),
  description: z.string().max(10000),
  rules: z.string().max(50000),
  prize_pool: z.string().max(100),
});

export type EditLeagueInput = z.infer<typeof EditLeagueSchema>;
