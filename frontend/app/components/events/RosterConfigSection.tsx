/**
 * Roster template and placement settings for every event, series and
 * org-defaults form. Every form schema merges rosterConfigSchema, so the
 * narrowing casts below are sound.
 */

import { AlertTriangle, ArrowDown, ArrowUp, Plus } from 'lucide-react';
import { useEffect, useId } from 'react';
import {
  type Control,
  type FieldValues,
  useFieldArray,
  useFormContext,
  useFormState,
  useWatch,
} from 'react-hook-form';
import { IntegerInput } from '~/components/patterns/IntegerInput';
import { Alert, AlertDescription } from '~/components/ui/alert';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { Button } from '~/components/ui/button';
import { SecondaryButton } from '~/components/ui/buttons';
import { TrashIconButton } from '~/components/ui/buttons/icons';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import { useGateMetrics } from '~/hooks/useGateMetrics';
import { DiscordRolePicker } from './DiscordRolePicker';
import { EVENT_SECTION_FIELDS } from './form/settingsFields';
import {
  capacityTotal,
  MAX_ROSTERS,
  MAYBE_PLACEMENT_LABELS,
  MAYBE_PLACEMENTS,
  MULTI_ROSTER_FIT_LABELS,
  MULTI_ROSTER_FITS,
  newGate,
  newRoster,
  newSeat,
  ON_MISSING_LABELS,
  PRE_CULL_PROMOTION_LABELS,
  PRE_CULL_PROMOTIONS,
  type RosterConfigFields,
  SEAT_FILL_MODE_LABELS,
  SEAT_KIND_LABELS,
  seatTotal,
  TEMPLATE_SEAT_KINDS,
} from './rosterConfig';

const META = EVENT_SECTION_FIELDS.rosters;
const ON_MISSING = ['out_of_range', 'last_tier'] as const;
const FILL_MODES = ['staff_grant', 'auto_role'] as const;

type Rosters = `roster_template.rosters.${number}`;

const SYNC_NOTES = {
  event:
    'Once the event has signups, name, capacity and gate changes still apply, but added or removed rosters and changed special seats do not.',
  series:
    'Upcoming events that already have signups keep their rosters and special seats; name, capacity and gate changes still apply.',
} as const;

interface RosterConfigSectionProps<T extends FieldValues & RosterConfigFields> {
  control: Control<T>;
  organizationId: number;
  /** Explain which template changes an event with signups keeps out. */
  syncNote?: 'event' | 'series';
  maxPlayersTestId?: string;
}

export function RosterConfigSection<
  T extends FieldValues & RosterConfigFields,
>({
  control: parentControl,
  organizationId,
  syncNote,
  maxPlayersTestId = 'roster-max-players-input',
}: RosterConfigSectionProps<T>) {
  const control = parentControl as unknown as Control<RosterConfigFields>;
  const { setValue, getValues } = useFormContext<RosterConfigFields>();
  const template = useWatch({ control, name: 'roster_template' });
  const custom = template != null;
  const total = custom ? capacityTotal(template) : null;
  const modeId = useId();

  // Discord previews read max_players from the form.
  useEffect(() => {
    if (total !== null && getValues('max_players') !== total) {
      setValue('max_players', total);
    }
  }, [total, getValues, setValue]);

  const setMode = (mode: string) => {
    if (mode === 'custom' && !custom) {
      const capacity = getValues('max_players') ?? undefined;
      setValue(
        'roster_template',
        { rosters: [newRoster([], capacity)] },
        { shouldDirty: true },
      );
    } else if (mode === 'single' && custom) {
      setValue('max_players', capacityTotal(template) || null, {
        shouldDirty: true,
      });
      setValue('roster_template', null, { shouldDirty: true });
    }
  };

  return (
    <div className="flex flex-col gap-6" data-testid="roster-config-section">
      <div className="flex flex-col gap-4">
        <h4 className="text-sm font-semibold text-foreground">Rosters</h4>
        <RadioGroup
          value={custom ? 'custom' : 'single'}
          onValueChange={setMode}
          aria-label={META.roster_template.label}
        >
          {(
            [
              ['single', 'Single roster (max players)'],
              ['custom', 'Several rosters (skill ranges, special seats)'],
            ] as const
          ).map(([mode, label]) => (
            <div key={mode} className="flex items-center gap-2">
              <RadioGroupItem
                value={mode}
                id={`${modeId}-${mode}`}
                data-testid={`roster-mode-${mode}`}
              />
              <Label
                htmlFor={`${modeId}-${mode}`}
                className="cursor-pointer text-sm font-normal"
              >
                {label}
              </Label>
            </div>
          ))}
        </RadioGroup>
        <p className="text-xs text-muted-foreground">
          {META.roster_template.description}.
        </p>

        {custom ? (
          <div className="flex flex-col gap-1">
            <Label>{META.max_players.label}</Label>
            <Input
              readOnly
              value={total ?? ''}
              data-testid={maxPlayersTestId}
              className="w-32"
            />
            <p className="text-xs text-muted-foreground">
              The rosters&apos; combined capacity.
            </p>
          </div>
        ) : (
          <FormField
            control={control}
            name="max_players"
            render={({ field }) => (
              <FormItem>
                <FormLabel>{META.max_players.label}</FormLabel>
                <FormControl>
                  <IntegerInput
                    data-testid={maxPlayersTestId}
                    className="w-32"
                    min={1}
                    nullable
                    name={field.name}
                    ref={field.ref}
                    onBlur={field.onBlur}
                    value={field.value}
                    onValueChange={field.onChange}
                    placeholder="No limit"
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        )}

        {custom && syncNote && (
          <Alert
            className="border-warning/50 [&>svg]:text-warning"
            data-testid="roster-sync-warning"
          >
            <AlertTriangle className="h-4 w-4" />
            <AlertDescription>{SYNC_NOTES[syncNote]}</AlertDescription>
          </Alert>
        )}

        {custom && (
          <RosterList control={control} organizationId={organizationId} />
        )}
        <TemplateError control={control} />
      </div>

      <div className="flex flex-col gap-4">
        <h4 className="text-sm font-semibold text-foreground">
          Seats and the waitlist
        </h4>
        <EnumSelect
          control={control}
          name="maybe_placement"
          options={MAYBE_PLACEMENTS}
          labels={MAYBE_PLACEMENT_LABELS}
          testId="roster-maybe-placement"
        />
        {custom && (
          <EnumSelect
            control={control}
            name="multi_roster_fit"
            options={MULTI_ROSTER_FITS}
            labels={MULTI_ROSTER_FIT_LABELS}
            testId="roster-multi-fit"
          />
        )}
        <EnumSelect
          control={control}
          name="pre_cull_promotion"
          options={PRE_CULL_PROMOTIONS}
          labels={PRE_CULL_PROMOTION_LABELS}
          testId="roster-pre-cull"
        />
        <FormField
          control={control}
          name="allow_single_game_signups"
          render={({ field }) => (
            <FormItem className="flex items-center gap-3">
              <FormControl>
                <input
                  type="checkbox"
                  checked={!!field.value}
                  onChange={field.onChange}
                  data-testid="roster-single-game"
                  className="h-4 w-4 rounded border-border accent-primary"
                />
              </FormControl>
              <FormLabel className="cursor-pointer text-sm font-medium">
                {META.allow_single_game_signups.label}
              </FormLabel>
            </FormItem>
          )}
        />
      </div>
    </div>
  );
}

function TemplateError({ control }: { control: Control<RosterConfigFields> }) {
  const { errors } = useFormState({ control, name: 'roster_template' });
  const message = errors.roster_template?.message;
  return message ? (
    <p className="text-sm text-destructive" data-testid="roster-template-error">
      {message}
    </p>
  ) : null;
}

function EnumSelect<
  N extends 'maybe_placement' | 'multi_roster_fit' | 'pre_cull_promotion',
>({
  control,
  name,
  options,
  labels,
  testId,
}: {
  control: Control<RosterConfigFields>;
  name: N;
  options: readonly RosterConfigFields[N][];
  labels: Record<RosterConfigFields[N], string>;
  testId: string;
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{META[name].label}</FormLabel>
          <BrandSelect value={field.value} onValueChange={field.onChange}>
            <FormControl>
              <BrandSelectTrigger className="w-full" data-testid={testId}>
                <SelectValue />
              </BrandSelectTrigger>
            </FormControl>
            <BrandSelectContent>
              {options.map((option) => (
                <BrandSelectItem
                  key={option}
                  value={option}
                  data-testid={`${testId}-${option}`}
                >
                  {labels[option]}
                </BrandSelectItem>
              ))}
            </BrandSelectContent>
          </BrandSelect>
          {META[name].description && (
            <FormDescription className="text-xs">
              {META[name].description}
            </FormDescription>
          )}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

function RosterList({
  control,
  organizationId,
}: {
  control: Control<RosterConfigFields>;
  organizationId: number;
}) {
  const { getValues } = useFormContext<RosterConfigFields>();
  const { fields, append, remove, move } = useFieldArray({
    control,
    name: 'roster_template.rosters',
  });

  const add = () => {
    const keys = (getValues('roster_template.rosters') ?? []).map((r) => r.key);
    append(newRoster(keys));
  };

  return (
    <div className="flex flex-col gap-4">
      {fields.map((roster, index) => (
        <RosterCard
          key={roster.id}
          control={control}
          index={index}
          count={fields.length}
          organizationId={organizationId}
          onMove={(to) => move(index, to)}
          onRemove={() => remove(index)}
        />
      ))}
      <SecondaryButton
        type="button"
        size="sm"
        onClick={add}
        disabled={fields.length >= MAX_ROSTERS}
        data-testid="roster-add"
      >
        <Plus className="h-4 w-4" />
        Add roster
      </SecondaryButton>
    </div>
  );
}

function RosterCard({
  control,
  index,
  count,
  organizationId,
  onMove,
  onRemove,
}: {
  control: Control<RosterConfigFields>;
  index: number;
  count: number;
  organizationId: number;
  onMove: (to: number) => void;
  onRemove: () => void;
}) {
  const base: Rosters = `roster_template.rosters.${index}`;
  const id = `roster-${index}`;
  const roster = useWatch({ control, name: base });
  const seats = roster ? seatTotal(roster) : 0;

  return (
    <div
      className="flex flex-col gap-4 rounded-md border border-border p-3"
      data-testid={id}
    >
      <div className="flex items-center gap-2">
        <p className="flex-1 text-sm font-semibold text-foreground">
          {roster?.name || `Roster ${index + 1}`}
        </p>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          touch
          aria-label="Move roster up"
          disabled={index === 0}
          onClick={() => onMove(index - 1)}
          data-testid={`${id}-up`}
        >
          <ArrowUp className="h-4 w-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          touch
          aria-label="Move roster down"
          disabled={index === count - 1}
          onClick={() => onMove(index + 1)}
          data-testid={`${id}-down`}
        >
          <ArrowDown className="h-4 w-4" />
        </Button>
        <TrashIconButton
          size="sm"
          tooltip="Remove roster"
          disabled={count <= 1}
          onClick={onRemove}
          data-testid={`${id}-remove`}
        />
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <TextField
          control={control}
          name={`${base}.name`}
          label="Name"
          testId={`${id}-name`}
        />

        <NumberField
          control={control}
          name={`${base}.capacity`}
          label="Capacity"
          min={1}
          testId={`${id}-capacity`}
        />
      </div>
      <p
        className="text-xs text-muted-foreground"
        data-testid={`${id}-seat-total`}
      >
        Special seats: {seats} of {roster?.capacity ?? 0}
      </p>

      <GateList control={control} base={base} id={id} />
      <SeatList
        control={control}
        base={base}
        id={id}
        organizationId={organizationId}
      />
    </div>
  );
}

function GateList({
  control,
  base,
  id,
}: {
  control: Control<RosterConfigFields>;
  base: Rosters;
  id: string;
}) {
  const { setValue, getValues } = useFormContext<RosterConfigFields>();
  const { data: metrics = [] } = useGateMetrics();
  const { fields, append, remove } = useFieldArray({
    control,
    name: `${base}.gates`,
  });

  const add = () => {
    const first = metrics[0];
    append(
      newGate(first?.key ?? 'dota_mmr_effective', first?.default_unit ?? ''),
    );
  };

  return (
    <div className="flex flex-col gap-3">
      <h5 className="text-sm font-medium text-foreground">
        Gates (skill ranges)
      </h5>
      {fields.length === 0 && (
        <p className="text-xs text-muted-foreground">
          No skill range: anyone can take a seat.
        </p>
      )}
      {fields.map((gate, g) => {
        const path = `${base}.gates.${g}` as const;
        const gid = `${id}-gate-${g}`;
        return (
          <div
            key={gate.id}
            className="flex flex-col gap-3 rounded-md border border-border p-3"
            data-testid={gid}
          >
            <div className="flex items-end gap-2">
              <FormField
                control={control}
                name={`${path}.metric`}
                render={({ field }) => (
                  <FormItem className="flex-1">
                    <FormLabel>Metric</FormLabel>
                    <BrandSelect
                      value={field.value}
                      onValueChange={(key) => {
                        field.onChange(key);
                        const unit = metrics.find(
                          (m) => m.key === key,
                        )?.default_unit;
                        if (unit && !getValues(`${path}.unit`)) {
                          setValue(`${path}.unit`, unit, { shouldDirty: true });
                        }
                      }}
                    >
                      <FormControl>
                        <BrandSelectTrigger
                          className="w-full"
                          data-testid={`${gid}-metric`}
                        >
                          <SelectValue placeholder="Pick a metric" />
                        </BrandSelectTrigger>
                      </FormControl>
                      <BrandSelectContent>
                        {metrics.map((metric) => (
                          <BrandSelectItem
                            key={metric.key}
                            value={metric.key}
                            data-testid={`${gid}-metric-${metric.key}`}
                          >
                            {metric.label}
                          </BrandSelectItem>
                        ))}
                      </BrandSelectContent>
                    </BrandSelect>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <TrashIconButton
                size="sm"
                tooltip="Remove gate"
                onClick={() => remove(g)}
                data-testid={`${gid}-remove`}
                className="mb-1"
              />
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <TextField
                control={control}
                name={`${path}.unit`}
                label="Unit"
                testId={`${gid}-unit`}
              />
              <NumberField
                control={control}
                name={`${path}.min`}
                label="Min"
                nullable
                placeholder="None"
                testId={`${gid}-min`}
              />
              <NumberField
                control={control}
                name={`${path}.max`}
                label="Max"
                nullable
                placeholder="None"
                testId={`${gid}-max`}
              />
              <NumberField
                control={control}
                name={`${path}.band_size`}
                label="Tier width"
                min={1}
                testId={`${gid}-band-size`}
              />
              <NumberField
                control={control}
                name={`${path}.band_count`}
                label="Waitlist tiers"
                min={0}
                testId={`${gid}-band-count`}
              />
              <FormField
                control={control}
                name={`${path}.on_missing`}
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Member has no value</FormLabel>
                    <BrandSelect
                      value={field.value}
                      onValueChange={field.onChange}
                    >
                      <FormControl>
                        <BrandSelectTrigger
                          className="w-full"
                          data-testid={`${gid}-on-missing`}
                        >
                          <SelectValue />
                        </BrandSelectTrigger>
                      </FormControl>
                      <BrandSelectContent>
                        {ON_MISSING.map((value) => (
                          <BrandSelectItem
                            key={value}
                            value={value}
                            data-testid={`${gid}-on-missing-${value}`}
                          >
                            {ON_MISSING_LABELS[value]}
                          </BrandSelectItem>
                        ))}
                      </BrandSelectContent>
                    </BrandSelect>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>
            <p className="text-xs text-muted-foreground">
              Members inside min and max can take a seat. Members outside wait
              on the waitlist in tiers, one tier per tier width, behind everyone
              closer; past the last tier they are outside the range and only
              staff can place them. Example: min 4000, width 500, 2 tiers: 3700
              is tier 1, 3200 is tier 2, 2900 is outside.
            </p>
          </div>
        );
      })}
      <SecondaryButton
        type="button"
        size="sm"
        onClick={add}
        data-testid={`${id}-gate-add`}
      >
        <Plus className="h-4 w-4" />
        Add gate
      </SecondaryButton>
    </div>
  );
}

function SeatList({
  control,
  base,
  id,
  organizationId,
}: {
  control: Control<RosterConfigFields>;
  base: Rosters;
  id: string;
  organizationId: number;
}) {
  const { setValue, getValues } = useFormContext<RosterConfigFields>();
  const { fields, append, remove } = useFieldArray({
    control,
    name: `${base}.special_seats`,
  });
  const seats = useWatch({ control, name: `${base}.special_seats` });

  return (
    <div className="flex flex-col gap-3">
      <h5 className="text-sm font-medium text-foreground">Special seats</h5>
      {fields.map((seat, s) => {
        const path = `${base}.special_seats.${s}` as const;
        const sid = `${id}-seat-${s}`;
        const priority = seats?.[s]?.kind === 'priority';
        return (
          <div
            key={seat.id}
            className="flex flex-col gap-3 rounded-md border border-border p-3"
            data-testid={sid}
          >
            <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-[1fr_6rem_1fr_auto]">
              <FormField
                control={control}
                name={`${path}.kind`}
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Kind</FormLabel>
                    <BrandSelect
                      value={field.value}
                      onValueChange={(kind) => {
                        field.onChange(kind);
                        if (
                          kind !== 'priority' &&
                          getValues(`${path}.fill_mode`) === 'auto_role'
                        ) {
                          setValue(`${path}.fill_mode`, 'staff_grant', {
                            shouldDirty: true,
                          });
                        }
                      }}
                    >
                      <FormControl>
                        <BrandSelectTrigger
                          className="w-full"
                          data-testid={`${sid}-kind`}
                        >
                          <SelectValue />
                        </BrandSelectTrigger>
                      </FormControl>
                      <BrandSelectContent>
                        {TEMPLATE_SEAT_KINDS.map((kind) => (
                          <BrandSelectItem
                            key={kind}
                            value={kind}
                            data-testid={`${sid}-kind-${kind}`}
                          >
                            {SEAT_KIND_LABELS[kind]}
                          </BrandSelectItem>
                        ))}
                      </BrandSelectContent>
                    </BrandSelect>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <NumberField
                control={control}
                name={`${path}.count`}
                label="Count"
                min={1}
                testId={`${sid}-count`}
              />
              <TextField
                control={control}
                name={`${path}.label`}
                label="Label"
                testId={`${sid}-label`}
              />
              <TrashIconButton
                size="sm"
                tooltip="Remove seat"
                onClick={() => remove(s)}
                data-testid={`${sid}-remove`}
                className="mb-1"
              />
            </div>
            <FormField
              control={control}
              name={`${path}.role_id`}
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{priority ? 'Role' : 'Role (optional)'}</FormLabel>
                  <div data-testid={`${sid}-role`}>
                    <DiscordRolePicker
                      organizationId={organizationId}
                      value={field.value ? [field.value] : []}
                      onChange={(ids) => field.onChange(ids.at(-1) ?? null)}
                      placeholder="Select a role"
                    />
                  </div>
                  <FormMessage />
                </FormItem>
              )}
            />
            <div className="flex flex-wrap items-end gap-4">
              {priority && (
                <FormField
                  control={control}
                  name={`${path}.fill_mode`}
                  render={({ field }) => (
                    <FormItem className="min-w-56 flex-1">
                      <FormLabel>Filled by</FormLabel>
                      <BrandSelect
                        value={field.value}
                        onValueChange={field.onChange}
                      >
                        <FormControl>
                          <BrandSelectTrigger
                            className="w-full"
                            data-testid={`${sid}-fill-mode`}
                          >
                            <SelectValue />
                          </BrandSelectTrigger>
                        </FormControl>
                        <BrandSelectContent>
                          {FILL_MODES.map((mode) => (
                            <BrandSelectItem
                              key={mode}
                              value={mode}
                              data-testid={`${sid}-fill-mode-${mode}`}
                            >
                              {SEAT_FILL_MODE_LABELS[mode]}
                            </BrandSelectItem>
                          ))}
                        </BrandSelectContent>
                      </BrandSelect>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              )}
              <FormField
                control={control}
                name={`${path}.maybe_allowed`}
                render={({ field }) => (
                  <FormItem className="flex items-center gap-3">
                    <FormControl>
                      <input
                        type="checkbox"
                        checked={!!field.value}
                        onChange={field.onChange}
                        data-testid={`${sid}-maybe`}
                        className="h-4 w-4 rounded border-border accent-primary"
                      />
                    </FormControl>
                    <FormLabel className="cursor-pointer text-sm font-normal">
                      Members who said Maybe can take it
                    </FormLabel>
                  </FormItem>
                )}
              />
            </div>
          </div>
        );
      })}
      <SecondaryButton
        type="button"
        size="sm"
        onClick={() => append(newSeat())}
        data-testid={`${id}-seat-add`}
      >
        <Plus className="h-4 w-4" />
        Add special seat
      </SecondaryButton>
    </div>
  );
}

type TextPath =
  | `${Rosters}.name`
  | `${Rosters}.gates.${number}.unit`
  | `${Rosters}.special_seats.${number}.label`;

function TextField({
  control,
  name,
  label,
  description,
  testId,
}: {
  control: Control<RosterConfigFields>;
  name: TextPath;
  label: string;
  description?: string;
  testId: string;
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <FormControl>
            <Input {...field} value={field.value ?? ''} data-testid={testId} />
          </FormControl>
          {description && (
            <FormDescription className="text-xs">{description}</FormDescription>
          )}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

type NumberPath =
  | `${Rosters}.capacity`
  | `${Rosters}.gates.${number}.${'min' | 'max' | 'band_size' | 'band_count'}`
  | `${Rosters}.special_seats.${number}.count`;

function NumberField({
  control,
  name,
  label,
  min,
  nullable = false,
  placeholder,
  testId,
}: {
  control: Control<RosterConfigFields>;
  name: NumberPath;
  label: string;
  min?: number;
  nullable?: boolean;
  placeholder?: string;
  testId: string;
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <FormControl>
            <IntegerInput
              data-testid={testId}
              min={min}
              nullable={nullable}
              placeholder={placeholder}
              name={field.name}
              ref={field.ref}
              onBlur={field.onBlur}
              value={field.value as number | null}
              onValueChange={field.onChange}
            />
          </FormControl>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}
