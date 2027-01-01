import { Armchair, Crown, Lock, Star, type LucideIcon } from 'lucide-react';
import { z } from 'zod';
import { OVERRIDE_REASON_MAX_LENGTH } from '~/components/api/overridesAPI';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';

export type SeatKind = 'reserved' | 'held' | 'captain' | 'priority';

export interface SeatLike {
  id: number;
  kind: SeatKind;
  label: string;
  signup: number | null;
  maybe_allowed?: boolean;
}

export const SEAT_KIND_LABELS: Record<SeatKind, string> = {
  reserved: 'Reserved',
  captain: 'Captain',
  priority: 'Priority',
  held: 'Held',
};

export const SEAT_KIND_ICONS: Record<SeatKind, LucideIcon> = {
  reserved: Armchair,
  captain: Crown,
  priority: Star,
  held: Lock,
};

/** Mirrors backend/events/discord/embeds.py `_seat_name`. */
export function seatName(seat: Pick<SeatLike, 'kind' | 'label'>): string {
  return seat.label || SEAT_KIND_LABELS[seat.kind];
}

/** Mirrors backend/events/rosters/seat_grant.py `may_take_special_seat`. */
export function isMaybeSignup(
  signup: Pick<EventSignupType, 'status' | 'commitment'>,
): boolean {
  return signup.status === 'tentative' || signup.commitment === 'maybe';
}

/** Each occupied special seat by the signup sitting in it. */
export function seatsBySignup(
  rosters: readonly EventRosterOut[] | undefined,
): Map<number, SeatLike> {
  const out = new Map<number, SeatLike>();
  for (const roster of rosters ?? []) {
    for (const seat of roster.seats) {
      if (seat.signup != null) out.set(seat.signup, seat);
    }
  }
  return out;
}

export const SEAT_REASON_MAX_LENGTH = 2000;
export const HOLD_NOTE_MAX_LENGTH = 200;

const reason = z
  .string()
  .trim()
  .min(1, 'Give a reason; it is recorded in signup history.')
  .max(SEAT_REASON_MAX_LENGTH);

export const grantSeatFormSchema = z.object({
  signup_id: z.number({ message: 'Pick a member.' }).int().positive(),
  reason,
});
export type GrantSeatFormValues = z.infer<typeof grantSeatFormSchema>;

export const releaseSeatFormSchema = z.object({
  to: z.enum(['fill', 'none']),
  reason,
});
export type ReleaseSeatFormValues = z.infer<typeof releaseSeatFormSchema>;

export const holdSeatFormSchema = z.object({
  discord_id: z
    .string()
    .trim()
    .regex(/^(\d{17,20})?$/, 'A Discord user ID is 17 to 20 digits.'),
  note: z
    .string()
    .trim()
    .min(1, 'Say who the seat is held for.')
    .max(HOLD_NOTE_MAX_LENGTH),
});
export type HoldSeatFormValues = z.infer<typeof holdSeatFormSchema>;

export const SORT_REASON_REQUIRED =
  'Give a reason; it is recorded in signup history.';

export const sortSignupFormSchema = z.object({
  roster_key: z.string().min(1, 'Pick a roster.'),
  force_main: z.boolean(),
  reason: z.string().max(OVERRIDE_REASON_MAX_LENGTH),
});
export type SortSignupFormValues = z.infer<typeof sortSignupFormSchema>;

/** The Sort form schema, with the reason required under the staff reason policy. */
export function sortSignupSchemaFor(reasonRequired: boolean) {
  return reasonRequired
    ? sortSignupFormSchema.extend({
        reason: z
          .string()
          .trim()
          .min(1, SORT_REASON_REQUIRED)
          .max(OVERRIDE_REASON_MAX_LENGTH),
      })
    : sortSignupFormSchema;
}
