import { zodResolver } from '@hookform/resolvers/zod';
import type { ReactNode } from 'react';
import { useForm, type Control, type FieldPath } from 'react-hook-form';
import { toast } from 'sonner';
import { DAY_LABELS } from '~/components/events/schemas';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { FormDialog } from '~/components/ui/dialogs';
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { Textarea } from '~/components/ui/textarea';
import { EVENT_TIMEZONES, formatTimezoneLabel } from '~/lib/timezones';
import { FORMAT_LABELS, POINTS_MODEL_LABELS } from '../format';
import {
  toastSeasonError,
  useCreateSeason,
  useUpdateSeason,
} from '../mutations';
import {
  lockedFieldHint,
  lockedFields,
  playoffSizeLowerOnly,
} from '../permissions';
import {
  SeasonFormSchema,
  safeTimezone,
  seasonFormDefaults,
  seasonFormFromDetail,
  toSeasonCreate,
  toSeasonUpdate,
  type SeasonDateField,
  type SeasonDetail,
  type SeasonFormValues,
  type SeasonUpdate,
} from '../schemas';

export type SeasonFormMode =
  | { kind: 'create'; leagueId: number; leagueTimezone: string }
  | { kind: 'edit'; season: SeasonDetail };

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: SeasonFormMode;
  onSaved?: (season: SeasonDetail) => void;
}

const DATE_LABELS: Record<SeasonDateField, string> = {
  registration_opens_at: 'Registration opens',
  registration_closes_at: 'Registration closes',
  roster_lock_at: 'Roster lock',
  season_starts_at: 'Season starts',
};

const BEST_OF = [1, 2, 3] as const;
const PLAYOFF_SIZES = [0, 2, 4, 8] as const;
const PLAYOFF_BEST_OF = [1, 3, 5] as const;

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1 text-sm font-semibold text-muted-foreground">
        {title}
      </legend>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}

interface FieldProps {
  control: Control<SeasonFormValues>;
  name: FieldPath<SeasonFormValues>;
  label: string;
  locked?: string;
  hint?: string;
}

function NumberField({
  control,
  name,
  label,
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
              data-testid={`season-form-${name}`}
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
                data-testid={`season-form-${name}`}
              >
                <SelectValue />
              </BrandSelectTrigger>
            </FormControl>
            <BrandSelectContent>
              {options.map((o) => (
                <BrandSelectItem
                  key={o.value}
                  value={o.value}
                  data-testid={`season-form-${name}-option-${o.value}`}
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

/**
 * Create or edit a season; dates are entered in the season timezone. Mount it
 * only while open so each opening starts from the stored values.
 */
export function SeasonFormDialog({ open, onOpenChange, mode, onSaved }: Props) {
  const season = mode.kind === 'edit' ? mode.season : null;
  const leagueTimezone = mode.kind === 'create' ? mode.leagueTimezone : 'UTC';
  const form = useForm<SeasonFormValues>({
    resolver: zodResolver(SeasonFormSchema),
    defaultValues: season
      ? seasonFormFromDetail(season)
      : seasonFormDefaults(leagueTimezone),
  });

  const create = useCreateSeason(mode.kind === 'create' ? mode.leagueId : 0);
  const update = useUpdateSeason(season ?? { pk: 0, league_id: 0 });
  const isSubmitting = create.isPending || update.isPending;

  const locked = season ? lockedFields(season) : new Set<keyof SeasonUpdate>();
  const lockHint = (field: keyof SeasonUpdate) =>
    season && locked.has(field) ? lockedFieldHint(season, field) : undefined;
  const format = form.watch('format');
  const timezone = safeTimezone(form.watch('timezone'));
  const tzHint = `In ${formatTimezoneLabel(timezone)}`;
  const timezones = EVENT_TIMEZONES.includes(
    timezone as (typeof EVENT_TIMEZONES)[number],
  )
    ? EVENT_TIMEZONES
    : [timezone, ...EVENT_TIMEZONES];
  const lowerOnly = !!season && playoffSizeLowerOnly(season.status);
  const playoffSizes = lowerOnly
    ? PLAYOFF_SIZES.filter((n) => n <= season.playoff_size)
    : PLAYOFF_SIZES;

  async function onSubmit(values: SeasonFormValues) {
    if (isSubmitting) return;
    try {
      const saved = season
        ? await update.mutateAsync(toSeasonUpdate(values, season))
        : await create.mutateAsync(toSeasonCreate(values));
      toast.success(season ? 'Season saved' : 'Season created');
      onOpenChange(false);
      onSaved?.(saved);
    } catch (err) {
      toastSeasonError(
        err,
        season ? 'Could not save the season' : 'Could not create the season',
      );
    }
  }

  const control = form.control;
  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={season ? 'Edit season' : 'New season'}
      submitLabel={season ? 'Save' : 'Create'}
      isSubmitting={isSubmitting}
      onSubmit={form.handleSubmit(onSubmit)}
      size="lg"
      data-testid="season-form-dialog"
      submitTestId="season-form-submit"
    >
      <Form {...form}>
        <Group title="Basics">
          <FormField
            control={control}
            name="name"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Name</FormLabel>
                <FormControl>
                  <Input
                    placeholder="Season N when left blank"
                    data-testid="season-form-name"
                    {...field}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="description"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Description</FormLabel>
                <FormControl>
                  <Textarea rows={3} {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        </Group>

        <Group title="Dates">
          <FormField
            control={control}
            name="timezone"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Timezone</FormLabel>
                <BrandSelect
                  value={field.value}
                  onValueChange={field.onChange}
                  disabled={!!lockHint('timezone')}
                >
                  <FormControl>
                    <BrandSelectTrigger
                      className="w-full"
                      data-testid="season-form-timezone"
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
                  {lockHint('timezone') ??
                    'Dates and the weekly match slot use this timezone.'}
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
          {(Object.keys(DATE_LABELS) as SeasonDateField[]).map((name) => (
            <FormField
              key={name}
              control={control}
              name={name}
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{DATE_LABELS[name]}</FormLabel>
                  <FormControl>
                    <Input
                      type="datetime-local"
                      data-testid={`season-form-${name}`}
                      {...field}
                    />
                  </FormControl>
                  <FormDescription data-testid={`season-form-${name}-tz`}>
                    {tzHint}
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />
          ))}
        </Group>

        <Group title="Roster">
          <NumberField
            control={control}
            name="roster_min"
            label="Minimum roster"
            locked={lockHint('roster_min')}
          />
          <NumberField
            control={control}
            name="roster_max"
            label="Maximum roster"
            locked={lockHint('roster_max')}
          />
          <NumberField
            control={control}
            name="team_mmr_total_cap"
            label="Team MMR total cap"
            locked={lockHint('team_mmr_total_cap')}
            hint="Sum of the players' MMR. Substitutes don't count. Leave blank for no cap."
            nullable
          />
          <NumberField
            control={control}
            name="player_mmr_cap"
            label="Maximum player MMR"
            locked={lockHint('player_mmr_cap')}
            hint="No rostered player or substitute may be above this. Leave blank for no cap."
            nullable
          />
        </Group>

        <Group title="Format">
          <ChoiceField
            control={control}
            name="format"
            label="Format"
            locked={lockHint('format')}
            options={Object.entries(FORMAT_LABELS).map(([value, label]) => ({
              value,
              label,
            }))}
          />
          {format === 'swiss' && (
            <NumberField
              control={control}
              name="swiss_rounds"
              label="Swiss rounds"
              locked={lockHint('swiss_rounds')}
              nullable
            />
          )}
          <ChoiceField
            control={control}
            name="match_best_of"
            label="Match best of"
            locked={lockHint('match_best_of')}
            options={BEST_OF.map((n) => ({
              value: String(n),
              label: `Bo${n}`,
            }))}
            parse={Number}
          />
          <ChoiceField
            control={control}
            name="points_model"
            label="Points"
            locked={lockHint('points_model')}
            options={Object.entries(POINTS_MODEL_LABELS).map(
              ([value, label]) => ({ value, label }),
            )}
          />
        </Group>

        <Group title="Schedule">
          <ChoiceField
            control={control}
            name="match_weekday"
            label="Match day"
            locked={lockHint('match_weekday')}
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
                    disabled={!!lockHint('match_time')}
                    data-testid="season-form-match_time"
                    {...field}
                  />
                </FormControl>
                <FormDescription>
                  {lockHint('match_time') ?? tzHint}
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
          <NumberField
            control={control}
            name="reschedule_window_days"
            label="Reschedule window (days)"
            locked={lockHint('reschedule_window_days')}
          />
        </Group>

        <Group title="Playoffs">
          <ChoiceField
            control={control}
            name="playoff_size"
            label="Playoff teams"
            locked={lockHint('playoff_size')}
            hint={lowerOnly ? 'Can only be lowered now.' : undefined}
            options={playoffSizes.map((n) => ({
              value: String(n),
              label: n === 0 ? 'No playoffs' : `Top ${n}`,
            }))}
            parse={Number}
          />
          <ChoiceField
            control={control}
            name="playoff_best_of"
            label="Playoff best of"
            locked={lockHint('playoff_best_of')}
            options={PLAYOFF_BEST_OF.map((n) => ({
              value: String(n),
              label: `Bo${n}`,
            }))}
            parse={Number}
          />
        </Group>
      </Form>
    </FormDialog>
  );
}
