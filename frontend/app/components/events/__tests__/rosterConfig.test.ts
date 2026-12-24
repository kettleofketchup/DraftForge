import { describe, expect, it, vi } from 'vitest';
import {
  applyRosterTemplateErrors,
  rosterTemplateErrorPath,
} from '../form/applyRosterTemplateErrors';
import {
  newRoster,
  nextRosterKey,
  rosterConfigFrom,
  rosterConfigSchema,
  rosterTemplateFormSchema,
  withDerivedMaxPlayers,
} from '../rosterConfig';
import type { RosterTemplate } from '../rosters.generated';

const gate = {
  metric: 'dota_mmr_reported',
  unit: 'mmr',
  min: 4000,
  max: null,
  band_size: 500,
  band_count: 2,
  on_missing: 'out_of_range' as const,
};
const seat = {
  kind: 'captain' as const,
  count: 2,
  label: '',
  role_id: null,
  fill_mode: 'staff_grant' as const,
  maybe_allowed: false,
};

function template(): RosterTemplate {
  return {
    rosters: [
      {
        key: 'high',
        name: 'High',
        capacity: 10,
        gates: [gate],
        special_seats: [seat],
      },
      { key: 'low', name: 'Low', capacity: 6, gates: [], special_seats: [] },
    ],
  };
}

function issues(value: unknown) {
  const result = rosterTemplateFormSchema.safeParse(value);
  return result.success
    ? []
    : result.error.issues.map((i) => [i.path.join('.'), i.message]);
}

describe('rosterTemplateFormSchema', () => {
  it('accepts a two-roster gated template', () => {
    expect(issues(template())).toEqual([]);
  });

  it('puts seats over capacity on the capacity input', () => {
    const t = template();
    t.rosters[1].capacity = 1;
    t.rosters[1].special_seats = [{ ...seat, count: 2 }];
    expect(issues(t)).toEqual([
      ['rosters.1.capacity', 'Special seats (2) exceed capacity (1).'],
    ]);
  });

  it('flags unbounded and inverted gates on min', () => {
    const t = template();
    t.rosters[0].gates = [
      { ...gate, min: null, max: null },
      { ...gate, min: 5000, max: 4000 },
    ];
    expect(issues(t)).toEqual([
      ['rosters.0.gates.0.min', 'Set a gate min or max.'],
      ['rosters.0.gates.1.min', 'Gate min must not exceed max.'],
    ]);
  });

  it('needs a role on priority seats and auto_role only on them', () => {
    const t = template();
    t.rosters[0].special_seats = [
      { ...seat, kind: 'priority' },
      { ...seat, count: 1, fill_mode: 'auto_role' },
    ];
    expect(issues(t)).toEqual([
      ['rosters.0.special_seats.0.role_id', 'Priority seats need a role.'],
      [
        'rosters.0.special_seats.1.fill_mode',
        'Only priority seats can be taken by role.',
      ],
    ]);
  });

  it('rejects duplicate keys and bad slugs', () => {
    const t = template();
    t.rosters[1].key = 'high';
    expect(issues(t)).toEqual([
      ['rosters.1.name', 'Roster keys must be unique.'],
    ]);
    t.rosters[1].key = 'Bad Key';
    expect(issues(t).map(([path]) => path)).toEqual(['rosters.1.key']);
  });
});

describe('rosterConfigFrom', () => {
  it('fills defaults and treats max_players 0 as no limit', () => {
    expect(rosterConfigFrom({ max_players: 0 })).toEqual({
      max_players: null,
      roster_template: null,
      maybe_placement: 'separate',
      multi_roster_fit: 'awaiting_sort',
      pre_cull_promotion: 'line_order',
      allow_single_game_signups: false,
    });
  });

  it('copies the template', () => {
    const source = {
      roster_template: template(),
      maybe_placement: 'fill_list' as const,
    };
    const values = rosterConfigFrom(source);
    expect(values.roster_template).toEqual(source.roster_template);
    expect(values.roster_template).not.toBe(source.roster_template);
    expect(values.max_players).toBe(16);
    expect(rosterConfigSchema.safeParse(values).success).toBe(true);
  });
});

describe('withDerivedMaxPlayers', () => {
  it('sums capacities with custom rosters and leaves single rosters alone', () => {
    expect(
      withDerivedMaxPlayers({ max_players: 3, roster_template: template() })
        .max_players,
    ).toBe(16);
    expect(
      withDerivedMaxPlayers({ max_players: 3, roster_template: null })
        .max_players,
    ).toBe(3);
  });
});

describe('new rosters', () => {
  it('starts with main and picks unused keys after', () => {
    expect(newRoster([], 12)).toMatchObject({
      key: 'main',
      name: 'Main',
      capacity: 12,
    });
    expect(nextRosterKey(['main', 'roster-2'])).toBe('roster-3');
    expect(newRoster(['main']).key).toBe('roster-2');
  });
});

describe('applyRosterTemplateErrors', () => {
  it('maps locations to the inputs the client checks use', () => {
    expect(rosterTemplateErrorPath('rosters.0')).toBe('rosters.0.capacity');
    expect(rosterTemplateErrorPath('rosters.1.name')).toBe('rosters.1.name');
    expect(rosterTemplateErrorPath('rosters.1.key')).toBe('rosters.1.name');
    expect(rosterTemplateErrorPath('rosters.0.gates.1')).toBe(
      'rosters.0.gates.1.min',
    );
    expect(rosterTemplateErrorPath('rosters.0.gates.1.band_size')).toBe(
      'rosters.0.gates.1.band_size',
    );
    expect(rosterTemplateErrorPath('rosters.0.special_seats.0')).toBe(
      'rosters.0.special_seats.0.role_id',
    );
    expect(rosterTemplateErrorPath('rosters')).toBeNull();
  });

  it('sets each server message on its field', () => {
    const setError = vi.fn();
    const error = {
      response: {
        data: {
          roster_template: [
            'rosters.0: Special seats (4) exceed capacity (3).',
            'rosters.1.gates.0.band_size: Input should be greater than 0',
          ],
        },
      },
    };
    expect(applyRosterTemplateErrors({ setError }, error)).toBe(true);
    expect(setError.mock.calls).toEqual([
      [
        'roster_template.rosters.0.capacity',
        { type: 'server', message: 'Special seats (4) exceed capacity (3).' },
      ],
      [
        'roster_template.rosters.1.gates.0.band_size',
        { type: 'server', message: 'Input should be greater than 0' },
      ],
    ]);
  });

  it('puts template-level messages on the template', () => {
    const setError = vi.fn();
    const error = {
      response: { data: { roster_template: ['Roster keys must be unique.'] } },
    };
    expect(applyRosterTemplateErrors({ setError }, error)).toBe(true);
    expect(setError).toHaveBeenCalledWith('roster_template', {
      type: 'server',
      message: 'Roster keys must be unique.',
    });
    expect(
      applyRosterTemplateErrors({ setError }, { response: { data: {} } }),
    ).toBe(false);
  });
});
