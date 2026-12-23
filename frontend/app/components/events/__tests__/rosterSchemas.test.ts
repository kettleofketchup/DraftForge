import { describe, expect, it } from 'vitest';
import { eventResponseSchema, eventSignupSchema } from '../schemas';

const rosterFields = eventResponseSchema.pick({
  roster_template: true,
  maybe_placement: true,
  rosters: true,
});

const placementFields = eventSignupSchema.pick({
  roster: true,
  placement: true,
  fill_tier: true,
  placement_locked: true,
  forced: true,
  priority_role_id: true,
  placed_at: true,
});

const roster = {
  id: 1,
  key: 'main',
  name: 'Main',
  order: 0,
  capacity: 10,
  gates: [],
  tournament: null,
  seats: [
    {
      id: 3,
      kind: 'held',
      label: '',
      role_id: '',
      fill_mode: 'staff_grant',
      maybe_allowed: false,
      held_for_discord_id: '',
      held_for_note: 'Late arrival',
      signup: null,
      granted_by: null,
      granted_at: null,
    },
  ],
};

describe('event roster fields', () => {
  it('parses rosters and a null template', () => {
    const parsed = rosterFields.parse({
      roster_template: null,
      maybe_placement: 'separate',
      rosters: [roster],
    });
    expect(parsed.rosters?.[0].seats[0].kind).toBe('held');
    expect(parsed.roster_template).toBeNull();
  });

  it('rejects an unknown seat kind', () => {
    const bad = { ...roster, seats: [{ ...roster.seats[0], kind: 'vip' }] };
    expect(rosterFields.safeParse({ rosters: [bad] }).success).toBe(false);
  });

  it('allows payloads without roster fields', () => {
    expect(rosterFields.parse({}).rosters).toBeUndefined();
  });
});

describe('signup placement fields', () => {
  it('defaults when the backend omits them', () => {
    expect(placementFields.parse({})).toEqual({
      roster: null,
      placement: 'none',
      fill_tier: null,
      placement_locked: false,
      forced: false,
      priority_role_id: '',
      placed_at: null,
    });
  });

  it('keeps a fill placement', () => {
    const parsed = placementFields.parse({
      roster: 4,
      placement: 'fill',
      fill_tier: 0,
    });
    expect([parsed.roster, parsed.placement, parsed.fill_tier]).toEqual([
      4,
      'fill',
      0,
    ]);
  });
});
