import { safeTimeZone } from '~/features/standing/periods';
import {
  EventState,
  SIGNUP_CLOSE_MODES,
  SIGNUP_WINDOW_DEFAULTS,
  type SignupCloseMode,
  type SignupOpenMode,
  type SignupWindowFields,
} from './schemas';

interface SignupWindowSource {
  staff_signup_lead_minutes?: number | null;
  contributor_signup_lead_minutes?: number | null;
  contributor_min_points?: number | null;
  signup_close_mode?: string | null;
  signup_deadline_hours?: number | null;
}

function isCloseMode(mode: string | null | undefined): mode is SignupCloseMode {
  return (SIGNUP_CLOSE_MODES as readonly string[]).includes(mode ?? '');
}

/** Form values for SignupWindowSection from a loaded event, series or org defaults. */
export function signupWindowFrom(
  source: SignupWindowSource,
): SignupWindowFields {
  return {
    staff_signup_lead_minutes: source.staff_signup_lead_minutes ?? null,
    contributor_signup_lead_minutes:
      source.contributor_signup_lead_minutes ?? null,
    contributor_min_points:
      source.contributor_min_points ??
      SIGNUP_WINDOW_DEFAULTS.contributor_min_points,
    signup_close_mode: isCloseMode(source.signup_close_mode)
      ? source.signup_close_mode
      : SIGNUP_WINDOW_DEFAULTS.signup_close_mode,
    signup_deadline_hours: source.signup_deadline_hours ?? null,
  };
}

const MINUTES_PER_HOUR = 60;
const MINUTES_PER_DAY = 24 * MINUTES_PER_HOUR;

/** "3 days 2 h", "1 day", "45 min". */
export function formatLead(minutes: number): string {
  const total = Math.max(0, Math.round(minutes));
  const days = Math.floor(total / MINUTES_PER_DAY);
  const hours = Math.floor((total % MINUTES_PER_DAY) / MINUTES_PER_HOUR);
  const mins = total % MINUTES_PER_HOUR;
  const parts = [
    days ? `${days} ${days === 1 ? 'day' : 'days'}` : '',
    hours ? `${hours} h` : '',
    mins ? `${mins} min` : '',
  ].filter(Boolean);
  return parts.length ? parts.join(' ') : '0 min';
}

export function formatInTimeZone(date: Date, timeZone: string): string {
  const zone = safeTimeZone(timeZone);
  return new Intl.DateTimeFormat(undefined, {
    timeZone: zone,
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  }).format(date);
}

export type TimelineKey = 'staff' | 'contributors' | 'everyone' | 'close';

export interface TimelineRow {
  key: TimelineKey;
  label: string;
  text: string;
}

export interface TimelineValues extends SignupWindowFields {
  signup_open_mode: SignupOpenMode;
  signups_open_hours_before: number;
}

/** A single event's times; without it the timeline reads as offsets from the start. */
export interface TimelineTiming {
  scheduledAt: Date;
  endsAt: Date | null;
  timeZone: string;
}

function beforeStart(minutes: number, timing?: TimelineTiming): string {
  if (timing) {
    const at = new Date(timing.scheduledAt.getTime() - minutes * 60_000);
    return formatInTimeZone(at, timing.timeZone);
  }
  if (minutes === 0) return 'At the start';
  return `${formatLead(minutes)} before start`;
}

function closeText(values: TimelineValues, timing?: TimelineTiming): string {
  const deadline = values.signup_deadline_hours;
  if (deadline != null) {
    const at = beforeStart(deadline * MINUTES_PER_HOUR, timing);
    return values.signup_close_mode === 'roll_call'
      ? `${at}, or when roll call starts if earlier`
      : at;
  }
  if (values.signup_close_mode === 'start') return beforeStart(0, timing);
  if (values.signup_close_mode === 'end') {
    return timing?.endsAt
      ? formatInTimeZone(timing.endsAt, timing.timeZone)
      : 'When the event ends';
  }
  return 'When roll call starts';
}

/** Who may sign up when, earliest first; ranks appear only with a lead. */
export function signupTimeline(
  values: TimelineValues,
  timing?: TimelineTiming,
): TimelineRow[] {
  const scheduled = values.signup_open_mode === 'scheduled';
  const openBefore = values.signups_open_hours_before * MINUTES_PER_HOUR;
  const ranks: TimelineRow[] = (
    [
      ['staff', 'Staff', values.staff_signup_lead_minutes ?? 0],
      [
        'contributors',
        'Contributors',
        values.contributor_signup_lead_minutes ?? 0,
      ],
    ] as const
  )
    .filter(([, , lead]) => lead > 0)
    .sort((a, b) => b[2] - a[2])
    .map(([key, label, lead]) => ({
      key,
      label,
      text: scheduled
        ? beforeStart(openBefore + lead, timing)
        : `${formatLead(lead)} before everyone`,
    }));
  const everyone =
    values.signup_open_mode === 'scheduled'
      ? beforeStart(openBefore, timing)
      : values.signup_open_mode === 'immediate'
        ? 'Immediately'
        : 'When staff open sign-ups';
  return [
    ...ranks,
    { key: 'everyone', label: 'Everyone', text: everyone },
    { key: 'close', label: 'Sign-ups close', text: closeText(values, timing) },
  ];
}

type AcceptingEvent = {
  state: string;
  scheduled_at: string;
  ends_at?: string | null;
  signup_close_mode?: SignupCloseMode;
  signup_deadline_hours?: number | null;
};

const ACCEPTING_STATES: Record<SignupCloseMode, readonly string[]> = {
  roll_call: [EventState.SIGNUPS_OPEN],
  start: [EventState.SIGNUPS_OPEN, EventState.ROLL_CALL],
  end: [EventState.SIGNUPS_OPEN, EventState.ROLL_CALL, EventState.IN_PROGRESS],
};

/** The earliest timed close; null when only the state closes sign-ups. Mirrors backend closes_at. */
export function signupClosesAt(event: AcceptingEvent): Date | null {
  const start = new Date(event.scheduled_at).getTime();
  const candidates: number[] = [];
  if (event.signup_close_mode === 'start') candidates.push(start);
  if (event.signup_close_mode === 'end' && event.ends_at)
    candidates.push(new Date(event.ends_at).getTime());
  if (event.signup_deadline_hours != null)
    candidates.push(start - event.signup_deadline_hours * 3_600_000);
  const valid = candidates.filter((t) => !Number.isNaN(t));
  return valid.length ? new Date(Math.min(...valid)) : null;
}

/** Whether members can still manage a sign-up they hold: the state alone. */
export function signupsManageable(event: AcceptingEvent): boolean {
  return ACCEPTING_STATES[event.signup_close_mode ?? 'roll_call'].includes(
    event.state,
  );
}

/** Whether the event takes self sign-ups now, by its state and close mode. */
export function signupsAccepting(
  event: AcceptingEvent,
  now: Date = new Date(),
): boolean {
  const mode = event.signup_close_mode ?? 'roll_call';
  if (!ACCEPTING_STATES[mode].includes(event.state)) return false;
  const closes = signupClosesAt(event);
  return closes === null || now < closes;
}
