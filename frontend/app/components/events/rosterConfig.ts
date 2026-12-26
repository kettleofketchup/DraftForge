/**
 * Roster settings shared by the event, series and org-defaults forms: the
 * roster template (backend/events/rosters/schemas.py RosterTemplate) and the
 * four placement settings (backend/events/models/config.py).
 */

import { z } from 'zod';
import {
  type GateSpec,
  type RosterSpec,
  type RosterTemplate,
  RosterTemplateSchema,
  type SpecialSeatSpec,
} from '~/components/events/rosters.generated';

// backend/events/constants.py MaybePlacement, MultiRosterFit, PreCullPromotion.
export const MAYBE_PLACEMENTS = ['separate', 'fill_list'] as const;
export const MULTI_ROSTER_FITS = ['awaiting_sort', 'first_roster'] as const;
export const PRE_CULL_PROMOTIONS = ['line_order', 'main_tier0_only'] as const;
export type MaybePlacement = (typeof MAYBE_PLACEMENTS)[number];
export type MultiRosterFit = (typeof MULTI_ROSTER_FITS)[number];
export type PreCullPromotion = (typeof PRE_CULL_PROMOTIONS)[number];

export const MAYBE_PLACEMENT_LABELS: Record<MaybePlacement, string> = {
  separate: 'Under Maybe, not on the waitlist',
  fill_list: 'On the waitlist, marked Maybe',
};
export const MULTI_ROSTER_FIT_LABELS: Record<MultiRosterFit, string> = {
  awaiting_sort: 'Hold them until staff pick a roster',
  first_roster: 'Put them on the first roster they fit',
};
export const PRE_CULL_PROMOTION_LABELS: Record<PreCullPromotion, string> = {
  line_order: 'Next in line, closest tier first (signed up or Maybe)',
  main_tier0_only: 'Only members who signed up (not Maybe) and fit every range',
};

export const TEMPLATE_SEAT_KINDS = ['reserved', 'captain', 'priority'] as const;
export type TemplateSeatKind = (typeof TEMPLATE_SEAT_KINDS)[number];
export const SEAT_KIND_LABELS: Record<TemplateSeatKind, string> = {
  reserved: 'Reserved',
  captain: 'Captain',
  priority: 'Priority role',
};
export const SEAT_FILL_MODE_LABELS: Record<
  SpecialSeatSpec['fill_mode'],
  string
> = {
  staff_grant: 'Staff grant it',
  auto_role: 'Members with the role take it',
};
export const ON_MISSING_LABELS: Record<GateSpec['on_missing'], string> = {
  out_of_range: 'Outside the range (staff place them)',
  last_tier: 'Last waitlist tier',
};

export const MAX_ROSTERS = 8;
export const DEFAULT_ROSTER_CAPACITY = 10;

export const seatTotal = (roster: Pick<RosterSpec, 'special_seats'>): number =>
  roster.special_seats.reduce((sum, seat) => sum + (seat.count || 0), 0);

export const capacityTotal = (template: RosterTemplate): number =>
  template.rosters.reduce((sum, roster) => sum + (roster.capacity || 0), 0);

/** The pydantic model validators, each pathed to the input that fixes it. */
export const rosterTemplateFormSchema = RosterTemplateSchema.superRefine(
  (template, ctx) => {
    const seen = new Set<string>();
    template.rosters.forEach((roster, r) => {
      if (seen.has(roster.key)) {
        ctx.addIssue({
          code: 'custom',
          path: ['rosters', r, 'name'],
          message: 'Roster keys must be unique.',
        });
      }
      seen.add(roster.key);
      roster.gates.forEach((gate, g) => {
        const message =
          gate.min == null && gate.max == null
            ? 'Set a gate min or max.'
            : gate.min != null && gate.max != null && gate.min > gate.max
              ? 'Gate min must not exceed max.'
              : null;
        if (message) {
          ctx.addIssue({
            code: 'custom',
            path: ['rosters', r, 'gates', g, 'min'],
            message,
          });
        }
      });
      roster.special_seats.forEach((seat, s) => {
        if (seat.kind === 'priority' && seat.role_id == null) {
          ctx.addIssue({
            code: 'custom',
            path: ['rosters', r, 'special_seats', s, 'role_id'],
            message: 'Priority seats need a role.',
          });
        }
        if (seat.fill_mode === 'auto_role' && seat.kind !== 'priority') {
          ctx.addIssue({
            code: 'custom',
            path: ['rosters', r, 'special_seats', s, 'fill_mode'],
            message: 'Only priority seats can be taken by role.',
          });
        }
      });
      const seats = seatTotal(roster);
      if (seats > roster.capacity) {
        ctx.addIssue({
          code: 'custom',
          path: ['rosters', r, 'capacity'],
          message: `Special seats (${seats}) exceed capacity (${roster.capacity}).`,
        });
      }
    });
  },
);

export const rosterConfigSchema = z.object({
  max_players: z.number().int().min(1).nullable(),
  roster_template: rosterTemplateFormSchema.nullable(),
  maybe_placement: z.enum(MAYBE_PLACEMENTS),
  multi_roster_fit: z.enum(MULTI_ROSTER_FITS),
  pre_cull_promotion: z.enum(PRE_CULL_PROMOTIONS),
  allow_single_game_signups: z.boolean(),
});
export type RosterConfigFields = z.infer<typeof rosterConfigSchema>;

export const ROSTER_CONFIG_DEFAULTS: RosterConfigFields = {
  max_players: null,
  roster_template: null,
  maybe_placement: 'separate',
  multi_roster_fit: 'awaiting_sort',
  pre_cull_promotion: 'line_order',
  allow_single_game_signups: false,
};

/** Roster settings as an event, series or org-defaults response carries them. */
export interface RosterSettings {
  max_players?: number | null;
  roster_template?: RosterTemplate | null;
  maybe_placement?: MaybePlacement;
  multi_roster_fit?: MultiRosterFit;
  pre_cull_promotion?: PreCullPromotion;
  allow_single_game_signups?: boolean;
}

/** Form values for RosterConfigSection; the template is copied so edits never touch the source. */
export function rosterConfigFrom(
  source: RosterSettings | null | undefined,
): RosterConfigFields {
  const D = ROSTER_CONFIG_DEFAULTS;
  const template = source?.roster_template;
  return {
    max_players: template
      ? capacityTotal(template)
      : source?.max_players || null,
    roster_template: template ? structuredClone(template) : null,
    maybe_placement: source?.maybe_placement ?? D.maybe_placement,
    multi_roster_fit: source?.multi_roster_fit ?? D.multi_roster_fit,
    pre_cull_promotion: source?.pre_cull_promotion ?? D.pre_cull_promotion,
    allow_single_game_signups:
      source?.allow_single_game_signups ?? D.allow_single_game_signups,
  };
}

/** With custom rosters, max_players is their summed capacity. */
export function withDerivedMaxPlayers<
  T extends Pick<RosterConfigFields, 'max_players' | 'roster_template'>,
>(values: T): T {
  if (!values.roster_template) return values;
  return { ...values, max_players: capacityTotal(values.roster_template) };
}

/** A key like `roster-2` that no roster in `taken` uses. */
export function nextRosterKey(taken: readonly string[]): string {
  for (let n = taken.length + 1; ; n += 1) {
    const key = `roster-${n}`;
    if (!taken.includes(key)) return key;
  }
}

export function newRoster(
  taken: readonly string[],
  capacity: number = DEFAULT_ROSTER_CAPACITY,
): RosterSpec {
  const key = taken.length === 0 ? 'main' : nextRosterKey(taken);
  return {
    key,
    name: taken.length === 0 ? 'Main' : `Roster ${taken.length + 1}`,
    capacity,
    gates: [],
    special_seats: [],
  };
}

export function newGate(metric: string, unit: string): GateSpec {
  return {
    metric,
    unit,
    min: null,
    max: null,
    band_size: 500,
    band_count: 0,
    on_missing: 'out_of_range',
  };
}

export function newSeat(): SpecialSeatSpec {
  return {
    kind: 'reserved',
    count: 1,
    label: '',
    role_id: null,
    fill_mode: 'staff_grant',
    maybe_allowed: false,
  };
}
