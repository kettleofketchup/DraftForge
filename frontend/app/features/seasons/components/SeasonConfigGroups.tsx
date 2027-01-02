import type { ReactNode } from 'react';
import type { Control, FieldPath } from 'react-hook-form';
import { DAY_LABELS } from '~/components/events/schemas';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { EVENT_TIMEZONES, formatTimezoneLabel } from '~/lib/timezones';
import { FORMAT_LABELS, POINTS_MODEL_LABELS } from '../format';
import type { SeasonConfigValues } from '../schemas';

const BEST_OF = [1, 2, 3] as const;
export const PLAYOFF_SIZES = [0, 2, 4, 8] as const;
const PLAYOFF_BEST_OF = [1, 3, 5] as const;

export function Group({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1 text-sm font-semibold text-muted-foreground">
        {title}
      </legend>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}

/** `Control` is invariant, so a wider form's control needs narrowing to the config fields. */
function configControl<T extends SeasonConfigValues>(
  control: Control<T>,
): Control<SeasonConfigValues> {
  return control as unknown as Control<SeasonConfigValues>;
}

interface FieldProps {
  control: Control<SeasonConfigValues>;
  name: FieldPath<SeasonConfigValues>;
  label: string;
  testIdPrefix: string;
  locked?: string;
  hint?: string;
}

function NumberField({
  control,
  name,
  label,
  testIdPrefix,
  locked,
  hint,
  nullable = false,
}: FieldProps & { nullable?: boolean }) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <FormControl>
            <Input
              type="number"
              inputMode="numeric"
              disabled={!!locked}
              data-testid={`${testIdPrefix}-${name}`}
              name={field.name}
              ref={field.ref}
              onBlur={field.onBlur}
              value={
                field.value === null || field.value === undefined
                  ? ''
                  : String(field.value)
              }
              onChange={(e) => {
                const raw = e.target.value;
                if (raw === '') field.onChange(nullable ? null : Number.NaN);
                else field.onChange(Number(raw));
              }}
            />
          </FormControl>
          {(locked ?? hint) && (
            <FormDescription>{locked ?? hint}</FormDescription>
          )}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

interface ChoiceFieldProps extends FieldProps {
  options: readonly { value: string; label: string }[];
  parse?: (value: string) => unknown;
}

function ChoiceField({
  control,
  name,
  label,
  testIdPrefix,
  locked,
  hint,
  options,
  parse = (v) => v,
}: ChoiceFieldProps) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <BrandSelect
            value={String(field.value)}
            onValueChange={(v) => field.onChange(parse(v))}
            disabled={!!locked}
          >
            <FormControl>
              <BrandSelectTrigger
                className="w-full"
                data-testid={`${testIdPrefix}-${name}`}
              >
                <SelectValue />
              </BrandSelectTrigger>
            </FormControl>
            <BrandSelectContent>
              {options.map((o) => (
                <BrandSelectItem
                  key={o.value}
                  value={o.value}
                  data-testid={`${testIdPrefix}-${name}-option-${o.value}`}
                >
                  {o.label}
                </BrandSelectItem>
              ))}
            </BrandSelectContent>
          </BrandSelect>
          {(locked ?? hint) && (
            <FormDescription>{locked ?? hint}</FormDescription>
          )}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

interface TimezoneFieldProps<T extends SeasonConfigValues> {
  control: Control<T>;
  /** The form's current, valid timezone. */
  timezone: string;
  testIdPrefix: string;
  locked?: string;
}

export function TimezoneField<T extends SeasonConfigValues>({
  control: formControl,
  timezone,
  testIdPrefix,
  locked,
}: TimezoneFieldProps<T>) {
  const control = configControl(formControl);
  const timezones = EVENT_TIMEZONES.includes(
    timezone as (typeof EVENT_TIMEZONES)[number],
  )
    ? EVENT_TIMEZONES
    : [timezone, ...EVENT_TIMEZONES];
  return (
    <FormField
      control={control}
      name="timezone"
      render={({ field }) => (
        <FormItem className="sm:col-span-2">
          <FormLabel>Timezone</FormLabel>
          <BrandSelect
            value={field.value}
            onValueChange={field.onChange}
            disabled={!!locked}
          >
            <FormControl>
              <BrandSelectTrigger
                className="w-full"
                data-testid={`${testIdPrefix}-timezone`}
              >
                <SelectValue />
              </BrandSelectTrigger>
            </FormControl>
            <BrandSelectContent>
              {timezones.map((tz) => (
                <BrandSelectItem key={tz} value={tz}>
                  {formatTimezoneLabel(tz)}
                </BrandSelectItem>
              ))}
            </BrandSelectContent>
          </BrandSelect>
          <FormDescription>
            {locked ?? 'Dates and the weekly match slot use this timezone.'}
          </FormDescription>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

interface SeasonConfigGroupsProps<T extends SeasonConfigValues> {
  control: Control<T>;
  format: SeasonConfigValues['format'];
  /** The form's current, valid timezone. */
  timezone: string;
  /** Why a field cannot be changed; undefined while it can. */
  lockHint?: (field: keyof SeasonConfigValues) => string | undefined;
  playoffSizes?: readonly SeasonConfigValues['playoff_size'][];
  lowerOnly?: boolean;
  /** Adds the timezone picker to Schedule, for forms without a Dates group. */
  showTimezone?: boolean;
  testIdPrefix: 'season-form' | 'template-form';
}

/** The reusable season rules, shared by the season and template forms. */
export function SeasonConfigGroups<T extends SeasonConfigValues>({
  control: formControl,
  format,
  timezone,
  lockHint,
  playoffSizes = PLAYOFF_SIZES,
  lowerOnly = false,
  showTimezone = false,
  testIdPrefix,
}: SeasonConfigGroupsProps<T>) {
  const control = configControl(formControl);
  const shared = { control, testIdPrefix };
  const tzHint = `In ${formatTimezoneLabel(timezone)}`;
  return (
    <>
      <Group title="Roster">
        <NumberField
          {...shared}
          name="roster_min"
          label="Minimum roster"
          locked={lockHint?.('roster_min')}
        />
        <NumberField
          {...shared}
          name="roster_max"
          label="Maximum roster"
          locked={lockHint?.('roster_max')}
        />
        <NumberField
          {...shared}
          name="team_mmr_total_cap"
          label="Team MMR total cap"
          locked={lockHint?.('team_mmr_total_cap')}
          hint="Sum of the players' MMR. Substitutes don't count. Leave blank for no cap."
          nullable
        />
        <NumberField
          {...shared}
          name="player_mmr_cap"
          label="Maximum player MMR"
          locked={lockHint?.('player_mmr_cap')}
          hint="No rostered player or substitute may be above this. Leave blank for no cap."
          nullable
        />
      </Group>

      <Group title="Format">
        <ChoiceField
          {...shared}
          name="format"
          label="Format"
          locked={lockHint?.('format')}
          options={Object.entries(FORMAT_LABELS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
        {format === 'swiss' && (
          <NumberField
            {...shared}
            name="swiss_rounds"
            label="Swiss rounds"
            locked={lockHint?.('swiss_rounds')}
            nullable
          />
        )}
        <ChoiceField
          {...shared}
          name="match_best_of"
          label="Match best of"
          locked={lockHint?.('match_best_of')}
          options={BEST_OF.map((n) => ({
            value: String(n),
            label: `Bo${n}`,
          }))}
          parse={Number}
        />
        <ChoiceField
          {...shared}
          name="points_model"
          label="Points"
          locked={lockHint?.('points_model')}
          options={Object.entries(POINTS_MODEL_LABELS).map(
            ([value, label]) => ({ value, label }),
          )}
        />
      </Group>

      <Group title="Schedule">
        {showTimezone && (
          <TimezoneField
            control={control}
            timezone={timezone}
            testIdPrefix={testIdPrefix}
            locked={lockHint?.('timezone')}
          />
        )}
        <ChoiceField
          {...shared}
          name="match_weekday"
          label="Match day"
          locked={lockHint?.('match_weekday')}
          options={DAY_LABELS.map((label, i) => ({
            value: String(i),
            label,
          }))}
          parse={Number}
        />
        <FormField
          control={control}
          name="match_time"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Match time</FormLabel>
              <FormControl>
                <Input
                  type="time"
                  disabled={!!lockHint?.('match_time')}
                  data-testid={`${testIdPrefix}-match_time`}
                  {...field}
                />
              </FormControl>
              <FormDescription>
                {lockHint?.('match_time') ?? tzHint}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        <NumberField
          {...shared}
          name="reschedule_window_days"
          label="Reschedule window (days)"
          locked={lockHint?.('reschedule_window_days')}
        />
      </Group>

      <Group title="Playoffs">
        <ChoiceField
          {...shared}
          name="playoff_size"
          label="Playoff teams"
          locked={lockHint?.('playoff_size')}
          hint={lowerOnly ? 'Can only be lowered now.' : undefined}
          options={playoffSizes.map((n) => ({
            value: String(n),
            label: n === 0 ? 'No playoffs' : `Top ${n}`,
          }))}
          parse={Number}
        />
        <ChoiceField
          {...shared}
          name="playoff_best_of"
          label="Playoff best of"
          locked={lockHint?.('playoff_best_of')}
          options={PLAYOFF_BEST_OF.map((n) => ({
            value: String(n),
            label: `Bo${n}`,
          }))}
          parse={Number}
        />
      </Group>
    </>
  );
}
