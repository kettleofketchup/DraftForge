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
  .object({ signup_id: z.number().int(), reason: z.string().max(2000) })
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

export const ReleaseSeatInSchema = z
  .object({ reason: z.string().max(2000), to: z.enum(['fill', 'none']) })
  .strict();
export type ReleaseSeatIn = z.infer<typeof ReleaseSeatInSchema>;

export const RosterEntrySchema = z.object({
  signup: z.number().int(),
  user: z.number().int(),
  status: z.string(),
  commitment: z.string(),
  fill_tier: z.union([z.number().int(), z.null()]),
  placement_locked: z.boolean(),
  forced: z.boolean(),
  priority_role_id: z.string(),
  line_seq: z.union([z.number().int(), z.null()]),
  signed_up_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  placed_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  in_special_seat: z.boolean(),
  seat_kind: z.union([z.string(), z.null()]),
});
export type RosterEntry = z.infer<typeof RosterEntrySchema>;

export const RosterSeatViewSchema = z.object({
  id: z.number().int(),
  kind: z.enum(['reserved', 'held', 'captain', 'priority']),
  label: z.string(),
  role_id: z.string(),
  role_name: z.string(),
  role_color: z.number().int(),
  signup: z.union([z.number().int(), z.null()]),
  held_for_discord_id: z.string(),
  held_for_note: z.string(),
});
export type RosterSeatView = z.infer<typeof RosterSeatViewSchema>;

export const RosterListViewSchema = z.object({
  id: z.number().int(),
  key: z.string(),
  name: z.string(),
  capacity: z.union([z.number().int(), z.null()]),
  special_seats: z.number().int(),
  general_capacity: z.union([z.number().int(), z.null()]),
  open_seats: z.union([z.number().int(), z.null()]),
  main: z.array(RosterEntrySchema),
  fill: z.array(RosterEntrySchema),
  seats: z.array(RosterSeatViewSchema),
  held: z.array(RosterSeatViewSchema),
});
export type RosterListView = z.infer<typeof RosterListViewSchema>;

export const RosterViewSchema = z.object({
  rosters: z.array(RosterListViewSchema),
  awaiting_sort: z.array(RosterEntrySchema),
  out_of_range: z.array(RosterEntrySchema),
});
export type RosterView = z.infer<typeof RosterViewSchema>;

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
  roster_view: RosterViewSchema,
  hold_seat_in: HoldSeatInSchema,
  grant_seat_in: GrantSeatInSchema,
  release_seat_in: ReleaseSeatInSchema,
});
export type EventRostersApi = z.infer<typeof EventRostersApiSchema>;
