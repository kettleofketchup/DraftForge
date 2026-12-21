/**
 * Early sign-up windows by rank and the sign-up close, for every event, series
 * and org-defaults form. Every form schema merges signupWindowSchema and
 * signupOpenSchema, so the narrowing casts below are sound.
 */

import { useId } from 'react';
import type { Control, FieldValues } from 'react-hook-form';
import { useWatch } from 'react-hook-form';
import type { z } from 'zod';
import { IntegerInput } from '~/components/patterns/IntegerInput';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import {
  localToUTC,
  type SignupCloseMode,
  type signupOpenSchema,
  type signupWindowSchema,
} from './schemas';
import {
  formatLead,
  signupTimeline,
  type TimelineTiming,
} from './signupWindow';

type SignupWindowFormFields = z.input<typeof signupWindowSchema> &
  z.input<typeof signupOpenSchema>;

type EventTimingFields = SignupWindowFormFields & {
  scheduled_at?: string;
  event_ends_at?: string;
  timezone?: string;
};

const MINUTES_PER_HOUR = 60;

export const SIGNUP_CLOSE_OPTIONS: readonly {
  mode: SignupCloseMode;
  label: string;
}[] = [
  { mode: 'roll_call', label: 'When roll call starts' },
  { mode: 'start', label: 'At the scheduled start' },
  { mode: 'end', label: 'When the event ends' },
];

export const LATE_SIGNUP_HELP =
  'Sign-ups during roll call or after the start join the waitlist.';
export const MANUAL_OPEN_NOTE =
  'Signups open manually, so rank windows count back from when staff open signups.';

interface SignupWindowSectionProps<
  T extends FieldValues & SignupWindowFormFields,
> {
  control: Control<T>;
  /** event: absolute times once the form has a start; series: offsets from the start. */
  preview: 'event' | 'series';
  disabled?: boolean;
}

function eventTiming(
  scheduledAt: string | undefined,
  endsAt: string | undefined,
  timeZone: string | undefined,
): TimelineTiming | undefined {
  if (!scheduledAt || !timeZone) return undefined;
  const start = new Date(localToUTC(scheduledAt, timeZone));
  if (Number.isNaN(start.getTime())) return undefined;
  const end = endsAt ? new Date(localToUTC(endsAt, timeZone)) : null;
  return {
    scheduledAt: start,
    endsAt: end && !Number.isNaN(end.getTime()) ? end : null,
    timeZone,
  };
}

export function SignupWindowSection<
  T extends FieldValues & SignupWindowFormFields,
>({
  control: parentControl,
  preview,
  disabled = false,
}: SignupWindowSectionProps<T>) {
  const control = parentControl as unknown as Control<EventTimingFields>;
  const idPrefix = useId();
  const [
    staffLead,
    contributorLead,
    closeMode,
    deadline,
    openMode,
    openHours,
    scheduledAt,
    endsAt,
    timeZone,
  ] = useWatch({
    control,
    name: [
      'staff_signup_lead_minutes',
      'contributor_signup_lead_minutes',
      'signup_close_mode',
      'signup_deadline_hours',
      'signup_open_mode',
      'signups_open_hours_before',
      'scheduled_at',
      'event_ends_at',
      'timezone',
    ],
  });
  const timing =
    preview === 'event'
      ? eventTiming(scheduledAt, endsAt, timeZone)
      : undefined;
  const timeline = signupTimeline(
    {
      staff_signup_lead_minutes: staffLead ?? null,
      contributor_signup_lead_minutes: contributorLead ?? null,
      contributor_min_points: 1,
      signup_close_mode: closeMode ?? 'roll_call',
      signup_deadline_hours: deadline ?? null,
      signup_open_mode: openMode ?? 'manual',
      signups_open_hours_before: openHours ?? 0,
    },
    timing,
  );
  const hasLead = !!staffLead || !!contributorLead;

  return (
    <div
      className="rounded-md border border-border p-3 space-y-4"
      data-testid="signup-window-section"
    >
      <div className="space-y-1">
        <p className="text-sm font-medium">Early sign-ups and close</p>
        <p className="text-xs text-muted-foreground">
          Staff and contributors can sign up before everyone else. Leave a lead
          empty for no early window.
        </p>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <LeadField
          control={control}
          name="staff_signup_lead_minutes"
          label="Staff lead (hours)"
          description="Org staff, league staff, the event host and helpers"
          testId="signup-window-staff-lead-input"
          disabled={disabled}
        />
        <LeadField
          control={control}
          name="contributor_signup_lead_minutes"
          label="Contributor lead (hours)"
          description="Members with enough contribution points"
          testId="signup-window-contributor-lead-input"
          disabled={disabled}
        />
      </div>
      <FormField
        control={control}
        name="contributor_min_points"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Contributor minimum points</FormLabel>
            <FormControl>
              <IntegerInput
                data-testid="signup-window-min-points-input"
                min={1}
                disabled={disabled}
                name={field.name}
                ref={field.ref}
                onBlur={field.onBlur}
                value={field.value}
                onValueChange={field.onChange}
              />
            </FormControl>
            <FormDescription>
              All-time contribution points a member needs to count as a
              contributor. Applies only when the organization has Contributions.
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="signup_close_mode"
        render={({ field }) => (
          <FormItem className="space-y-2">
            <FormLabel className="text-sm font-medium">
              When sign-ups close
            </FormLabel>
            <FormDescription className="text-xs">
              {LATE_SIGNUP_HELP}
            </FormDescription>
            <FormControl>
              <RadioGroup
                value={field.value}
                onValueChange={field.onChange}
                disabled={disabled}
              >
                {SIGNUP_CLOSE_OPTIONS.map((option) => (
                  <div key={option.mode} className="flex items-center gap-2">
                    <RadioGroupItem
                      value={option.mode}
                      id={`${idPrefix}-${option.mode}`}
                      data-testid={`signup-close-mode-${option.mode}`}
                    />
                    <Label
                      htmlFor={`${idPrefix}-${option.mode}`}
                      className="text-sm font-normal cursor-pointer"
                    >
                      {option.label}
                    </Label>
                  </div>
                ))}
              </RadioGroup>
            </FormControl>
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="signup_deadline_hours"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Close hours before start</FormLabel>
            <FormControl>
              <IntegerInput
                data-testid="signup-window-deadline-input"
                min={0}
                nullable
                placeholder="No deadline"
                disabled={disabled}
                name={field.name}
                ref={field.ref}
                onBlur={field.onBlur}
                value={field.value}
                onValueChange={field.onChange}
              />
            </FormControl>
            <FormDescription>
              Sign-ups close this many hours before the start. The earlier of
              this and the close above wins.
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <div className="space-y-2" data-testid="signup-window-timeline">
        <p className="text-sm font-medium">Timeline</p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {timeline.map((row) => (
            <div key={row.key} className="contents">
              <dt className="text-muted-foreground">{row.label}</dt>
              <dd data-testid={`signup-window-timeline-${row.key}`}>
                {row.text}
              </dd>
            </div>
          ))}
        </dl>
        {hasLead && openMode === 'manual' && (
          <p
            className="text-xs text-muted-foreground"
            data-testid="signup-window-manual-note"
          >
            {MANUAL_OPEN_NOTE}
          </p>
        )}
      </div>
    </div>
  );
}

function LeadField({
  control,
  name,
  label,
  description,
  testId,
  disabled,
}: {
  control: Control<EventTimingFields>;
  name: 'staff_signup_lead_minutes' | 'contributor_signup_lead_minutes';
  label: string;
  description: string;
  testId: string;
  disabled: boolean;
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => {
        const minutes = field.value ?? null;
        const wholeHours = minutes === null || minutes % MINUTES_PER_HOUR === 0;
        return (
          <FormItem>
            <FormLabel>{label}</FormLabel>
            <FormControl>
              <IntegerInput
                data-testid={testId}
                min={0}
                nullable
                placeholder="No early window"
                disabled={disabled}
                name={field.name}
                ref={field.ref}
                onBlur={field.onBlur}
                value={
                  minutes === null
                    ? null
                    : Math.round(minutes / MINUTES_PER_HOUR)
                }
                onValueChange={(hours) =>
                  field.onChange(
                    hours === null ? null : hours * MINUTES_PER_HOUR,
                  )
                }
              />
            </FormControl>
            <FormDescription>
              {wholeHours
                ? description
                : `Currently ${formatLead(minutes)} early`}
            </FormDescription>
            <FormMessage />
          </FormItem>
        );
      }}
    />
  );
}
