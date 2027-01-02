// GENERATED FILE - DO NOT EDIT.
// Source: backend/events/rosters/schemas.py
// Regenerate with: just py::gen-event-rosters
import { z } from 'zod';

export const EventRosterSeatOutSchema = z.object({
  id: z.number().int(),
  kind: z.enum(['reserved', 'held', 'captain', 'priority']),
  label: z.string(),
  role_id: z.string(),
  fill_mode: z.enum(['staff_grant', 'auto_role']),
  maybe_allowed: z.boolean(),
  held_for_discord_id: z.string(),
  held_for_note: z.string(),
  signup: z.union([z.number().int(), z.null()]),
  granted_by: z.union([z.number().int(), z.null()]),
  granted_at: z.union([z.string().datetime({ offset: true }), z.null()]),
});
export type EventRosterSeatOut = z.infer<typeof EventRosterSeatOutSchema>;

export const GateSpecSchema = z
  .object({
    metric: z.string().regex(new RegExp('^[a-z0-9_]{1,64}$')),
    unit: z.string().max(32),
    min: z.union([z.number().int(), z.null()]),
    max: z.union([z.number().int(), z.null()]),
    band_size: z.number().int().gt(0),
    band_count: z.number().int().gte(0),
    on_missing: z.enum(['out_of_range', 'last_tier']),
  })
  .strict();
export type GateSpec = z.infer<typeof GateSpecSchema>;

export const EventRosterOutSchema = z.object({
  id: z.number().int(),
  key: z.string(),
  name: z.string(),
  order: z.number().int(),
  capacity: z.union([z.number().int(), z.null()]),
  gates: z.array(GateSpecSchema),
  tournament: z.union([z.number().int(), z.null()]),
  seats: z.array(EventRosterSeatOutSchema),
});
export type EventRosterOut = z.infer<typeof EventRosterOutSchema>;

export const GrantSeatInSchema = z
  .object({
    signup_id: z.number().int(),
    reason: z.string().max(2000),
    acknowledged_codes: z.array(z.string().max(64)).max(100).optional(),
  })
  .strict();
export type GrantSeatIn = z.infer<typeof GrantSeatInSchema>;

export const HoldSeatInSchema = z
  .object({
    discord_id: z.union([
      z.string().regex(new RegExp('^\\d{17,20}$')),
      z.null(),
    ]),
    note: z.string().min(1).max(200),
  })
  .strict();
export type HoldSeatIn = z.infer<typeof HoldSeatInSchema>;

export const PlaceSignupInSchema = z
  .object({
    roster_key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9_-]{0,31}$')),
    list: z.enum(['main', 'fill', 'seat']),
    seat_id: z.union([z.number().int(), z.null()]),
    force_main: z.boolean(),
    reason: z.string().max(2000),
    acknowledged_codes: z.array(z.string().max(64)).max(100).optional(),
  })
  .strict();
export type PlaceSignupIn = z.infer<typeof PlaceSignupInSchema>;

export const ReleaseSeatInSchema = z
  .object({ reason: z.string().max(2000), to: z.enum(['fill', 'none']) })
  .strict();
export type ReleaseSeatIn = z.infer<typeof ReleaseSeatInSchema>;

export const RosterSeatViewSchema = z.object({
  id: z.number().int(),
  kind: z.enum(['reserved', 'held', 'captain', 'priority']),
  label: z.string(),
  signup: z.union([z.number().int(), z.null()]),
  held_for_discord_id: z.string(),
  held_for_note: z.string(),
});
export type RosterSeatView = z.infer<typeof RosterSeatViewSchema>;

export const SpecialSeatSpecSchema = z
  .object({
    kind: z.enum(['reserved', 'captain', 'priority']),
    count: z.number().int().gte(1),
    label: z.string().max(64),
    role_id: z.union([z.string().regex(new RegExp('^\\d{17,20}$')), z.null()]),
    fill_mode: z.enum(['staff_grant', 'auto_role']),
    maybe_allowed: z.boolean(),
  })
  .strict();
export type SpecialSeatSpec = z.infer<typeof SpecialSeatSpecSchema>;

export const RosterSpecSchema = z
  .object({
    key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9_-]{0,31}$')),
    name: z.string().min(1).max(64),
    capacity: z.number().int().gte(1),
    gates: z.array(GateSpecSchema),
    special_seats: z.array(SpecialSeatSpecSchema),
  })
  .strict();
export type RosterSpec = z.infer<typeof RosterSpecSchema>;

export const RosterTemplateSchema = z
  .object({ rosters: z.array(RosterSpecSchema).min(1).max(8) })
  .strict();
export type RosterTemplate = z.infer<typeof RosterTemplateSchema>;

export const EventRostersApiSchema = z.object({
  roster_template: RosterTemplateSchema,
  event_roster: EventRosterOutSchema,
  roster_seat_view: RosterSeatViewSchema,
  hold_seat_in: HoldSeatInSchema,
  grant_seat_in: GrantSeatInSchema,
  release_seat_in: ReleaseSeatInSchema,
  place_signup_in: PlaceSignupInSchema,
});
export type EventRostersApi = z.infer<typeof EventRostersApiSchema>;
