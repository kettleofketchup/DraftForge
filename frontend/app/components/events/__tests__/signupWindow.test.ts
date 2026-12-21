import { describe, expect, it } from 'vitest';
import {
  refineSignupWindow,
  SIGNUP_OPEN_DEFAULTS,
  SIGNUP_WINDOW_DEFAULTS,
  signupOpenSchema,
  signupWindowSchema,
} from '../schemas';
import {
  formatInTimeZone,
  formatLead,
  signupClosesAt,
  signupsAccepting,
  signupsManageable,
  signupTimeline,
  signupWindowFrom,
  type TimelineValues,
} from '../signupWindow';

const formSchema = signupOpenSchema
  .merge(signupWindowSchema)
  .superRefine(refineSignupWindow);

const valid = { ...SIGNUP_OPEN_DEFAULTS, ...SIGNUP_WINDOW_DEFAULTS };

function errorsFor(values: Partial<typeof valid>) {
  const result = formSchema.safeParse({ ...valid, ...values });
  return result.success
    ? {}
    : Object.fromEntries(
        result.error.issues.map((i) => [i.path.join('.'), i.message]),
      );
}

describe('signupWindowSchema', () => {
  it('accepts the defaults', () => {
    expect(errorsFor({})).toEqual({});
  });

  it.each(['staff_signup_lead_minutes', 'contributor_signup_lead_minutes'])(
    'rejects a negative %s and accepts zero and null',
    (field) => {
      expect(errorsFor({ [field]: -1 })).toHaveProperty(field);
      expect(errorsFor({ [field]: 0 })).toEqual({});
      expect(errorsFor({ [field]: null })).toEqual({});
    },
  );

  it('caps leads at 30 days', () => {
    expect(errorsFor({ staff_signup_lead_minutes: 43200 })).toEqual({});
    expect(errorsFor({ staff_signup_lead_minutes: 43201 })).toEqual({
      staff_signup_lead_minutes: 'Must be 720 hours (30 days) or fewer',
    });
  });

  it('needs at least one contributor point', () => {
    expect(errorsFor({ contributor_min_points: 0 })).toEqual({
      contributor_min_points: 'Must be at least 1 point',
    });
    expect(errorsFor({ contributor_min_points: 1 })).toEqual({});
  });

  it('bounds the deadline to 0..1440 hours', () => {
    expect(errorsFor({ signup_deadline_hours: -1 })).toHaveProperty(
      'signup_deadline_hours',
    );
    expect(errorsFor({ signup_deadline_hours: 1441 })).toHaveProperty(
      'signup_deadline_hours',
    );
    expect(errorsFor({ signup_deadline_hours: 0 })).toEqual({});
  });

  it('rejects a scheduled deadline at or past the opening', () => {
    const scheduled = {
      signup_open_mode: 'scheduled' as const,
      signups_open_hours_before: 48,
    };
    expect(errorsFor({ ...scheduled, signup_deadline_hours: 47 })).toEqual({});
    expect(
      errorsFor({ ...scheduled, signup_deadline_hours: 48 }),
    ).toHaveProperty('signup_deadline_hours');
    expect(
      errorsFor({ ...scheduled, signup_deadline_hours: 72 })
        .signup_deadline_hours,
    ).toMatch(/close before they open/);
  });

  it('does not compare the deadline with the open hours in manual mode', () => {
    expect(
      errorsFor({
        signup_open_mode: 'manual',
        signups_open_hours_before: 24,
        signup_deadline_hours: 100,
      }),
    ).toEqual({});
  });
});

describe('signupWindowFrom', () => {
  it('fills defaults for missing or unknown values', () => {
    expect(signupWindowFrom({ signup_close_mode: 'bogus' })).toEqual(
      SIGNUP_WINDOW_DEFAULTS,
    );
  });

  it('keeps loaded values', () => {
    const loaded = {
      staff_signup_lead_minutes: 120,
      contributor_signup_lead_minutes: 60,
      contributor_min_points: 5,
      signup_close_mode: 'end' as const,
      signup_deadline_hours: 2,
    };
    expect(signupWindowFrom(loaded)).toEqual(loaded);
  });
});

describe('formatLead', () => {
  it.each([
    [0, '0 min'],
    [45, '45 min'],
    [60, '1 h'],
    [1440, '1 day'],
    [3 * 1440 + 120, '3 days 2 h'],
    [1440 + 61, '1 day 1 h 1 min'],
  ])('%i minutes reads %s', (minutes, text) => {
    expect(formatLead(minutes)).toBe(text);
  });
});

const base: TimelineValues = {
  ...SIGNUP_WINDOW_DEFAULTS,
  signup_open_mode: 'scheduled',
  signups_open_hours_before: 72,
};

describe('signupTimeline', () => {
  it('shows offsets from the start without event times', () => {
    const rows = signupTimeline({
      ...base,
      staff_signup_lead_minutes: 2 * 60,
      contributor_signup_lead_minutes: 60,
    });
    expect(rows).toEqual([
      { key: 'staff', label: 'Staff', text: '3 days 2 h before start' },
      {
        key: 'contributors',
        label: 'Contributors',
        text: '3 days 1 h before start',
      },
      { key: 'everyone', label: 'Everyone', text: '3 days before start' },
      { key: 'close', label: 'Sign-ups close', text: 'When roll call starts' },
    ]);
  });

  it('orders ranks by the longer lead and leaves out ranks without one', () => {
    const rows = signupTimeline({
      ...base,
      staff_signup_lead_minutes: 0,
      contributor_signup_lead_minutes: 30,
    });
    expect(rows.map((r) => r.key)).toEqual([
      'contributors',
      'everyone',
      'close',
    ]);
  });

  it('shows absolute times in the event timezone on a single event', () => {
    const scheduledAt = new Date('2026-12-20T00:00:00Z');
    const endsAt = new Date('2026-12-20T03:00:00Z');
    const timing = { scheduledAt, endsAt, timeZone: 'America/New_York' };
    const rows = signupTimeline(
      {
        ...base,
        staff_signup_lead_minutes: 60,
        signup_close_mode: 'end',
      },
      timing,
    );
    const at = (iso: string) =>
      formatInTimeZone(new Date(iso), 'America/New_York');
    expect(rows).toEqual([
      { key: 'staff', label: 'Staff', text: at('2026-12-16T23:00:00Z') },
      { key: 'everyone', label: 'Everyone', text: at('2026-12-17T00:00:00Z') },
      {
        key: 'close',
        label: 'Sign-ups close',
        text: at('2026-12-20T03:00:00Z'),
      },
    ]);
  });

  it('lets the deadline win over the close mode', () => {
    const close = (values: Partial<TimelineValues>) =>
      signupTimeline({ ...base, ...values }).at(-1)?.text;
    expect(close({ signup_close_mode: 'start' })).toBe('At the start');
    expect(close({ signup_close_mode: 'end' })).toBe('When the event ends');
    expect(close({ signup_close_mode: 'end', signup_deadline_hours: 2 })).toBe(
      '2 h before start',
    );
    expect(close({ signup_deadline_hours: 2 })).toBe(
      '2 h before start, or when roll call starts if earlier',
    );
  });

  it('counts ranks back from the manual opening', () => {
    const rows = signupTimeline({
      ...base,
      signup_open_mode: 'manual',
      staff_signup_lead_minutes: 90,
    });
    expect(rows.slice(0, 2)).toEqual([
      { key: 'staff', label: 'Staff', text: '1 h 30 min before everyone' },
      { key: 'everyone', label: 'Everyone', text: 'When staff open sign-ups' },
    ]);
  });
});

describe('signupsAccepting', () => {
  const now = new Date('2026-12-15T12:00:00Z');
  const event = (overrides: Record<string, unknown>) => ({
    state: 'signups_open',
    scheduled_at: '2026-12-15T18:00:00Z',
    ends_at: null,
    signup_close_mode: 'roll_call' as const,
    signup_deadline_hours: null,
    ...overrides,
  });

  it.each([
    ['upcoming', 'end', false],
    ['signups_open', 'roll_call', true],
    ['roll_call', 'roll_call', false],
    ['roll_call', 'start', true],
    ['in_progress', 'start', false],
    ['in_progress', 'end', true],
    ['completed', 'end', false],
  ] as const)('%s with close mode %s -> %s', (state, mode, expected) => {
    expect(
      signupsAccepting(event({ state, signup_close_mode: mode }), now),
    ).toBe(expected);
  });

  it('closes roll call sign-ups at the start in start mode', () => {
    expect(
      signupsAccepting(
        event({
          state: 'roll_call',
          signup_close_mode: 'start',
          scheduled_at: '2026-12-15T10:00:00Z',
        }),
        now,
      ),
    ).toBe(false);
  });

  it('closes at the deadline', () => {
    expect(signupsAccepting(event({ signup_deadline_hours: 6 }), now)).toBe(
      false,
    );
    expect(signupsAccepting(event({ signup_deadline_hours: 5 }), now)).toBe(
      true,
    );
  });

  it('closes at ends_at in end mode', () => {
    const running = event({
      state: 'in_progress',
      signup_close_mode: 'end',
      scheduled_at: '2026-12-15T10:00:00Z',
    });
    expect(
      signupsAccepting({ ...running, ends_at: '2026-12-15T11:00:00Z' }, now),
    ).toBe(false);
    expect(
      signupsAccepting({ ...running, ends_at: '2026-12-15T13:00:00Z' }, now),
    ).toBe(true);
    expect(signupsAccepting(running, now)).toBe(true);
  });

  it('keeps held sign-ups manageable after a timed close', () => {
    const closed = event({ signup_deadline_hours: 6 });
    expect(signupsAccepting(closed, now)).toBe(false);
    expect(signupsManageable(closed)).toBe(true);
    expect(signupsManageable(event({ state: 'roll_call' }))).toBe(false);
  });

  it('treats a missing close mode as roll call', () => {
    const { signup_close_mode: _mode, ...legacy } = event({
      state: 'roll_call',
    });
    expect(signupsAccepting(legacy, now)).toBe(false);
  });

  it('reports the earliest timed close', () => {
    expect(
      signupClosesAt(
        event({ signup_close_mode: 'start', signup_deadline_hours: 1 }),
      ),
    ).toEqual(new Date('2026-12-15T17:00:00Z'));
    expect(signupClosesAt(event({}))).toBeNull();
  });
});
