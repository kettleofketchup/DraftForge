// GENERATED FILE - DO NOT EDIT.
// Source: backend/seasons/api_schemas.py
// Regenerate with: just py::gen-seasons-api
import { z } from 'zod';

export const DivisionCreateSchema = z
  .object({
    name: z.string().min(1).max(64),
    order: z.union([z.number().int().gte(0).lte(1000), z.null()]),
    mmr_cap: z.union([z.number().int().gte(1).lte(100000), z.null()]),
  })
  .strict();
export type DivisionCreate = z.infer<typeof DivisionCreateSchema>;

export const DivisionOutSchema = z
  .object({
    pk: z.number().int(),
    name: z.string(),
    order: z.number().int(),
    is_default: z.boolean(),
    mmr_cap: z.union([z.number().int(), z.null()]),
  })
  .strict();
export type DivisionOut = z.infer<typeof DivisionOutSchema>;

export const DivisionUpdateSchema = z
  .object({
    name: z.union([z.string().min(1).max(64), z.null()]),
    order: z.union([z.number().int().gte(0).lte(1000), z.null()]),
    mmr_cap: z.union([z.number().int().gte(1).lte(100000), z.null()]),
  })
  .strict();
export type DivisionUpdate = z.infer<typeof DivisionUpdateSchema>;

export const LeagueSeasonsViewerSchema = z
  .object({ can_manage: z.boolean() })
  .strict();
export type LeagueSeasonsViewer = z.infer<typeof LeagueSeasonsViewerSchema>;

export const SeasonCreateSchema = z
  .object({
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
    roster_min: z.number().int().gte(1).lte(50),
    roster_max: z.number().int().gte(1).lte(50),
    mmr_cap: z.union([z.number().int().gte(1).lte(100000), z.null()]),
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
  })
  .strict();
export type SeasonCreate = z.infer<typeof SeasonCreateSchema>;

export const SeasonErrorOutSchema = z
  .object({ detail: z.string(), code: z.string() })
  .strict();
export type SeasonErrorOut = z.infer<typeof SeasonErrorOutSchema>;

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
    viewer_can_register: z.boolean(),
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

export const SeasonSettingsBodySchema = z
  .object({ enabled: z.boolean() })
  .strict();
export type SeasonSettingsBody = z.infer<typeof SeasonSettingsBodySchema>;

export const SeasonSettingsOutSchema = z
  .object({ enabled: z.boolean() })
  .strict();
export type SeasonSettingsOut = z.infer<typeof SeasonSettingsOutSchema>;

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
    mmr_cap: z.union([z.number().int().gte(1).lte(100000), z.null()]),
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
    roster_min: z.number().int(),
    roster_max: z.number().int(),
    mmr_cap: z.union([z.number().int(), z.null()]),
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
    divisions: z.array(DivisionOutSchema),
    team_count: z.number().int(),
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
    error: SeasonErrorOutSchema,
  })
  .strict();
export type SeasonApi = z.infer<typeof SeasonApiSchema>;
