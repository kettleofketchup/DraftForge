import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog, FormDialog } from '~/components/ui/dialogs';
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
import { Label } from '~/components/ui/label';
import { Textarea } from '~/components/ui/textarea';
import { formatTimezoneLabel } from '~/lib/timezones';
import {
  toastSeasonError,
  useCreateSeason,
  useUpdateSeason,
} from '../mutations';
import { messagesSummary } from '../notificationRules';
import {
  lockedFieldHint,
  lockedFields,
  playoffSizeLowerOnly,
} from '../permissions';
import { useSeasonNotificationOptions, useSeasonTemplates } from '../queries';
import {
  SEASON_CONFIG_FIELDS,
  SeasonFormSchema,
  safeTimezone,
  seasonConfigDefaults,
  seasonConfigFromTemplate,
  seasonFormDefaults,
  seasonFormFromDetail,
  toSeasonCreate,
  toSeasonUpdate,
  type SeasonDateField,
  type SeasonDetail,
  type SeasonFormValues,
  type SeasonTemplateOut,
  type SeasonUpdate,
} from '../schemas';
import {
  Group,
  PLAYOFF_SIZES,
  SeasonConfigGroups,
  TimezoneField,
} from './SeasonConfigGroups';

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

const BUILT_IN = 'built-in';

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

  const createLeagueId = mode.kind === 'create' ? mode.leagueId : undefined;
  const templatesQuery = useSeasonTemplates(createLeagueId);
  const templates = templatesQuery.data;
  const templatesPending = mode.kind === 'create' && templatesQuery.isPending;
  const { data: notificationOptions } =
    useSeasonNotificationOptions(createLeagueId);
  const [templateId, setTemplateId] = useState<number | null>(null);
  const selected = templates?.find((t) => t.pk === templateId);
  const notifications =
    selected?.notifications ?? notificationOptions?.defaults;
  const [replacement, setReplacement] = useState<string | null>(null);
  const appliedConfig = useRef(seasonConfigDefaults(leagueTimezone));

  function rulesEdited(): boolean {
    const values = form.getValues();
    return SEASON_CONFIG_FIELDS.some(
      (field) => values[field] !== appliedConfig.current[field],
    );
  }

  function startFrom(template: SeasonTemplateOut | undefined) {
    const config = template
      ? seasonConfigFromTemplate(template)
      : seasonConfigDefaults(leagueTimezone);
    appliedConfig.current = config;
    setTemplateId(template?.pk ?? null);
    form.reset({ ...form.getValues(), ...config });
  }

  const startFromValue = (value: string) =>
    startFrom(templates?.find((t) => String(t.pk) === value));

  function onStartFromChange(value: string) {
    if (rulesEdited()) setReplacement(value);
    else startFromValue(value);
  }

  const templatesLoaded = useRef(false);
  useEffect(() => {
    if (!templates || templatesLoaded.current) return;
    templatesLoaded.current = true;
    const preset = templates.find((t) => t.is_default);
    if (preset && !rulesEdited()) startFrom(preset);
  });

  const locked = season ? lockedFields(season) : new Set<keyof SeasonUpdate>();
  const lockHint = (field: keyof SeasonUpdate) =>
    season && locked.has(field) ? lockedFieldHint(season, field) : undefined;
  const format = form.watch('format');
  const timezone = safeTimezone(form.watch('timezone'));
  const tzHint = `In ${formatTimezoneLabel(timezone)}`;
  const lowerOnly = !!season && playoffSizeLowerOnly(season.status);
  const playoffSizes = lowerOnly
    ? PLAYOFF_SIZES.filter((n) => n <= season.playoff_size)
    : PLAYOFF_SIZES;

  async function onSubmit(values: SeasonFormValues) {
    if (isSubmitting) return;
    try {
      const saved = season
        ? await update.mutateAsync(toSeasonUpdate(values, season))
        : await create.mutateAsync(toSeasonCreate(values, selected?.pk));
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
    <>
      <FormDialog
        open={open}
        onOpenChange={onOpenChange}
        title={season ? 'Edit season' : 'New season'}
        submitLabel={season ? 'Save' : 'Create'}
        isSubmitting={isSubmitting}
        submitDisabled={templatesPending}
        onSubmit={form.handleSubmit(onSubmit)}
        size="lg"
        data-testid="season-form-dialog"
        submitTestId="season-form-submit"
      >
        <Form {...form}>
          {templatesQuery.isError && !templates && (
            <div className="flex flex-col items-start gap-2">
              <p className="text-sm text-error" role="alert">
                Could not load the templates. The season will start from the
                built-in defaults.
              </p>
              <SecondaryButton
                size="sm"
                type="button"
                onClick={() => void templatesQuery.refetch()}
                data-testid="season-form-templates-retry"
              >
                Retry
              </SecondaryButton>
            </div>
          )}
          {(templatesPending || (templates && templates.length > 0)) && (
            <div className="flex flex-col gap-2">
              <Label htmlFor="season-form-template">Start from</Label>
              <BrandSelect
                value={
                  templatesPending
                    ? ''
                    : selected
                      ? String(selected.pk)
                      : BUILT_IN
                }
                onValueChange={onStartFromChange}
                disabled={templatesPending}
              >
                <BrandSelectTrigger
                  id="season-form-template"
                  className="w-full"
                  data-testid="season-form-template"
                >
                  <SelectValue placeholder="Loading..." />
                </BrandSelectTrigger>
                <BrandSelectContent>
                  <BrandSelectItem value={BUILT_IN}>
                    Built-in defaults
                  </BrandSelectItem>
                  {templates?.map((t) => (
                    <BrandSelectItem key={t.pk} value={String(t.pk)}>
                      {t.is_default ? `${t.name} (default)` : t.name}
                    </BrandSelectItem>
                  ))}
                </BrandSelectContent>
              </BrandSelect>
              <p className="text-sm text-muted-foreground">
                Fills in the rules below. Dates are yours to set.
              </p>
            </div>
          )}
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
            <TimezoneField
              control={control}
              timezone={timezone}
              testIdPrefix="season-form"
              locked={lockHint('timezone')}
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

          <SeasonConfigGroups
            control={control}
            format={format}
            timezone={timezone}
            lockHint={lockHint}
            playoffSizes={playoffSizes}
            lowerOnly={lowerOnly}
            testIdPrefix="season-form"
          />

          {mode.kind === 'create' &&
            notifications &&
            (selected && !notifications.enabled ? (
              <p
                className="text-sm text-warning"
                data-testid="season-form-notifications-line"
              >
                Discord messages are off in this template. This season will send
                nothing until you turn them on.
              </p>
            ) : (
              <p
                className="text-sm text-muted-foreground"
                data-testid="season-form-notifications-line"
              >
                {`Discord messages: ${messagesSummary(notifications)}${selected ? ` (from "${selected.name}")` : ''}. Change them after creating the season.`}
              </p>
            ))}
        </Form>
      </FormDialog>
      {replacement !== null && (
        <ConfirmDialog
          open
          onOpenChange={(o) => {
            if (!o) setReplacement(null);
          }}
          title="Replace your changes?"
          description="You changed some rules. Choosing another starting point replaces them. The name, description and dates stay."
          confirmLabel="Replace"
          variant="warning"
          onConfirm={() => startFromValue(replacement)}
          contentTestId="season-form-replace"
          confirmTestId="season-form-replace-confirm"
          cancelTestId="season-form-replace-cancel"
        />
      )}
    </>
  );
}
