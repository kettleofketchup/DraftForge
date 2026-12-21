// @vitest-environment jsdom
import { zodResolver } from '@hookform/resolvers/zod';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { describe, expect, it } from 'vitest';
import { z } from 'zod';
import { Form } from '~/components/ui/form';
import {
  refineSignupWindow,
  SIGNUP_OPEN_DEFAULTS,
  SIGNUP_WINDOW_DEFAULTS,
  signupOpenSchema,
  signupWindowSchema,
} from '../schemas';
import { formatInTimeZone } from '../signupWindow';
import { SignupWindowSection } from '../SignupWindowSection';
// Radix radio measures itself with ResizeObserver, which jsdom lacks.
import './eventModalFixtures';

const schema = signupOpenSchema
  .merge(signupWindowSchema)
  .extend({
    scheduled_at: z.string().optional(),
    event_ends_at: z.string().optional(),
    timezone: z.string().optional(),
  })
  .superRefine(refineSignupWindow);

type Values = z.input<typeof schema>;

function Harness({
  initial = {},
  preview = 'series',
  onValues,
}: {
  initial?: Partial<Values>;
  preview?: 'event' | 'series';
  onValues?: (v: Values) => void;
}) {
  const form = useForm<Values>({
    defaultValues: {
      ...SIGNUP_OPEN_DEFAULTS,
      ...SIGNUP_WINDOW_DEFAULTS,
      ...initial,
    },
    resolver: zodResolver(schema),
  });
  return (
    <Form {...form}>
      <form onSubmit={form.handleSubmit((v) => onValues?.(v))}>
        <SignupWindowSection control={form.control} preview={preview} />
        <button type="submit">go</button>
      </form>
    </Form>
  );
}

const timeline = (key: string) =>
  screen.getByTestId(`signup-window-timeline-${key}`).textContent;

describe('SignupWindowSection', () => {
  it('starts with no early windows and the roll call close', () => {
    render(<Harness />);
    expect(screen.getByTestId('signup-window-staff-lead-input')).toHaveValue(
      null,
    );
    expect(screen.getByTestId('signup-window-min-points-input')).toHaveValue(1);
    expect(screen.getByLabelText('When roll call starts')).toBeChecked();
    expect(screen.queryByTestId('signup-window-timeline-staff')).toBeNull();
    expect(timeline('close')).toBe('When roll call starts');
  });

  it('stores lead hours as minutes and an empty lead as null', async () => {
    let submitted: Values | undefined;
    render(
      <Harness
        initial={{ contributor_signup_lead_minutes: 120 }}
        onValues={(v) => (submitted = v)}
      />,
    );
    fireEvent.change(screen.getByTestId('signup-window-staff-lead-input'), {
      target: { value: '3' },
    });
    fireEvent.change(
      screen.getByTestId('signup-window-contributor-lead-input'),
      { target: { value: '' } },
    );
    fireEvent.click(screen.getByLabelText('When the event ends'));
    fireEvent.click(screen.getByText('go'));
    await waitFor(() =>
      expect(submitted).toMatchObject({
        staff_signup_lead_minutes: 180,
        contributor_signup_lead_minutes: null,
        signup_close_mode: 'end',
      }),
    );
  });

  it('blocks a deadline at or past the scheduled opening', async () => {
    let submitted: Values | undefined;
    render(
      <Harness
        initial={{
          signup_open_mode: 'scheduled',
          signups_open_hours_before: 24,
        }}
        onValues={(v) => (submitted = v)}
      />,
    );
    fireEvent.change(screen.getByTestId('signup-window-deadline-input'), {
      target: { value: '24' },
    });
    fireEvent.click(screen.getByText('go'));
    expect(
      await screen.findByText(/Sign-ups would close before they open/),
    ).toBeInTheDocument();
    expect(submitted).toBeUndefined();
  });

  it('shows offsets from the start on series and defaults', () => {
    render(
      <Harness
        initial={{
          signup_open_mode: 'scheduled',
          signups_open_hours_before: 72,
          staff_signup_lead_minutes: 120,
          signup_deadline_hours: 2,
          signup_close_mode: 'start',
        }}
      />,
    );
    expect(timeline('staff')).toBe('3 days 2 h before start');
    expect(timeline('everyone')).toBe('3 days before start');
    expect(timeline('close')).toBe('2 h before start');
  });

  it('shows absolute times in the event timezone on a single event', () => {
    render(
      <Harness
        preview="event"
        initial={{
          signup_open_mode: 'scheduled',
          signups_open_hours_before: 24,
          contributor_signup_lead_minutes: 60,
          signup_close_mode: 'start',
          scheduled_at: '2026-12-20T19:00',
          timezone: 'America/New_York',
        }}
      />,
    );
    const ny = (iso: string) =>
      formatInTimeZone(new Date(iso), 'America/New_York');
    expect(timeline('contributors')).toBe(ny('2026-12-19T23:00:00Z'));
    expect(timeline('everyone')).toBe(ny('2026-12-20T00:00:00Z'));
    expect(timeline('close')).toBe(ny('2026-12-21T00:00:00Z'));
  });

  it('falls back to offsets on an event with no start yet', () => {
    render(
      <Harness
        preview="event"
        initial={{
          signup_open_mode: 'scheduled',
          signups_open_hours_before: 24,
          scheduled_at: '',
          timezone: 'America/New_York',
        }}
      />,
    );
    expect(timeline('everyone')).toBe('1 day before start');
  });

  it('explains manual opening when a rank has a lead', () => {
    render(<Harness initial={{ staff_signup_lead_minutes: 60 }} />);
    expect(timeline('staff')).toBe('1 h before everyone');
    expect(screen.getByTestId('signup-window-manual-note')).toHaveTextContent(
      'count back from when staff open signups',
    );
  });

  it('notes a lead that is not whole hours', () => {
    render(<Harness initial={{ staff_signup_lead_minutes: 90 }} />);
    expect(screen.getByText('Currently 1 h 30 min early')).toBeInTheDocument();
  });
});
