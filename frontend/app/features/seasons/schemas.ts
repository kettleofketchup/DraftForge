import { z } from 'zod';
import { localToUTC, utcToLocalInput } from '~/components/events/schemas';
import {
  SeasonCreateSchema,
  SeasonMatchOutSchema,
  SeasonTeamOutSchema,
  SeasonTemplateWriteSchema,
  SeasonUpdateSchema,
  type EligibleUsersOut,
  type MemberRef,
  type MemberRefWithRole,
  type NotificationConfig,
  type SeasonCreate,
  type SeasonDetail,
  type SeasonMatchOut,
  type SeasonTemplateOut,
  type SeasonTemplateWrite,
  type UserSlimOut,
} from './api.generated';

export * from './api.generated';

export const SeasonTeamListSchema = z.array(SeasonTeamOutSchema);
export const SeasonMatchListSchema = z.array(SeasonMatchOutSchema);

export type SeasonStatus = SeasonDetail['status'];
export type SeasonFormat = SeasonDetail['format'];
export type Tiebreaker = SeasonDetail['tiebreakers'][number];
export type MatchStatus = SeasonMatchOut['status'];

export interface SeasonMatchFilters {
  stage?: SeasonMatchOut['stage'];
  round?: number;
  division?: number;
  team?: number;
}

/** Wire datetimes are ISO strings with an offset; null stays null. */
export function toDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export const SEASON_DATE_FIELDS = [
  'registration_opens_at',
  'registration_closes_at',
  'roster_lock_at',
  'season_starts_at',
] as const;
export type SeasonDateField = (typeof SEASON_DATE_FIELDS)[number];

export const SEASON_NAME_MAX = 100;
export const SEASON_DESCRIPTION_MAX = 10000;

const optionalInt = (min: number, max: number, message?: string) =>
  z.number().int(message).min(min, message).max(max, message).nullable();

const seasonConfigShape = {
  roster_min: z
    .number({ error: 'Roster minimum is required' })
    .int()
    .min(1)
    .max(50),
  roster_max: z
    .number({ error: 'Roster maximum is required' })
    .int()
    .min(1)
    .max(50),
  team_mmr_total_cap: optionalInt(
    1,
    500000,
    'Team MMR total cap must be between 1 and 500000',
  ),
  player_mmr_cap: optionalInt(
    1,
    20000,
    'Maximum player MMR must be between 1 and 20000',
  ),
  format: SeasonCreateSchema.shape.format,
  swiss_rounds: optionalInt(1, 31),
  match_best_of: SeasonCreateSchema.shape.match_best_of,
  points_model: SeasonCreateSchema.shape.points_model,
  match_weekday: z.number().int().min(0).max(6),
  match_time: z.string().regex(/^\d{2}:\d{2}$/, 'Match time is required'),
  timezone: z.string().min(1, 'Timezone is required'),
  reschedule_window_days: z.number().int().min(0).max(14),
  playoff_size: SeasonCreateSchema.shape.playoff_size,
  playoff_best_of: SeasonCreateSchema.shape.playoff_best_of,
};
export type SeasonConfigValues = z.infer<z.ZodObject<typeof seasonConfigShape>>;
export const SEASON_CONFIG_FIELDS = Object.keys(
  seasonConfigShape,
) as (keyof SeasonConfigValues)[];

function refineSeasonConfig(v: SeasonConfigValues, ctx: z.RefinementCtx): void {
  if (v.format === 'swiss' && v.swiss_rounds === null) {
    ctx.addIssue({
      code: 'custom',
      path: ['swiss_rounds'],
      message: 'Swiss seasons need a number of rounds',
    });
  }
  if (v.roster_min > v.roster_max) {
    ctx.addIssue({
      code: 'custom',
      path: ['roster_max'],
      message: 'Roster maximum must be at least the minimum',
    });
  }
}

/** The season form: dates are datetime-local strings in `timezone`, `match_time` is HH:MM. */
export const SeasonFormSchema = z
  .object({
    name: z
      .string()
      .max(
        SEASON_NAME_MAX,
        `Name must be at most ${SEASON_NAME_MAX} characters`,
      ),
    description: z
      .string()
      .max(
        SEASON_DESCRIPTION_MAX,
        `Description must be at most ${SEASON_DESCRIPTION_MAX} characters`,
      ),
    registration_opens_at: z.string(),
    registration_closes_at: z.string(),
    roster_lock_at: z.string(),
    season_starts_at: z.string(),
    ...seasonConfigShape,
  })
  .superRefine(refineSeasonConfig);
export type SeasonFormValues = z.infer<typeof SeasonFormSchema>;

/** A valid IANA zone, else UTC (the server's read fallback). */
export function safeTimezone(tz: string | null | undefined): string {
  if (!tz) return 'UTC';
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: tz });
    return tz;
  } catch {
    return 'UTC';
  }
}

export function seasonConfigDefaults(timezone: string): SeasonConfigValues {
  return {
    roster_min: 5,
    roster_max: 7,
    team_mmr_total_cap: null,
    player_mmr_cap: null,
    format: 'single_round_robin',
    swiss_rounds: null,
    match_best_of: 2,
    points_model: 'game_points',
    match_weekday: 0,
    match_time: '19:00',
    timezone: safeTimezone(timezone),
    reschedule_window_days: 3,
    playoff_size: 0,
    playoff_best_of: 3,
  };
}

export function seasonFormDefaults(timezone: string): SeasonFormValues {
  return {
    name: '',
    description: '',
    registration_opens_at: '',
    registration_closes_at: '',
    roster_lock_at: '',
    season_starts_at: '',
    ...seasonConfigDefaults(timezone),
  };
}

function configFromStored(
  stored: Pick<SeasonTemplateOut, keyof SeasonConfigValues>,
): SeasonConfigValues {
  return {
    roster_min: stored.roster_min,
    roster_max: stored.roster_max,
    team_mmr_total_cap: stored.team_mmr_total_cap,
    player_mmr_cap: stored.player_mmr_cap,
    format: stored.format,
    swiss_rounds: stored.swiss_rounds,
    match_best_of: stored.match_best_of,
    points_model: stored.points_model,
    match_weekday: stored.match_weekday,
    match_time: stored.match_time.slice(0, 5),
    timezone: safeTimezone(stored.timezone),
    reschedule_window_days: stored.reschedule_window_days,
    playoff_size: stored.playoff_size,
    playoff_best_of: stored.playoff_best_of,
  };
}

export function seasonConfigFromTemplate(
  template: SeasonTemplateOut,
): SeasonConfigValues {
  return configFromStored(template);
}

/** Pre-fills the form from a stored season, dates shown in the season timezone. */
export function seasonFormFromDetail(season: SeasonDetail): SeasonFormValues {
  const tz = safeTimezone(season.timezone);
  return {
    name: season.name,
    description: season.description,
    registration_opens_at: utcToLocalInput(season.registration_opens_at, tz),
    registration_closes_at: utcToLocalInput(season.registration_closes_at, tz),
    roster_lock_at: utcToLocalInput(season.roster_lock_at, tz),
    season_starts_at: utcToLocalInput(season.season_starts_at, tz),
    ...configFromStored(season),
  };
}

function dateToWire(value: string, tz: string): string | null {
  return value ? localToUTC(value, tz) : null;
}

function formToWire(values: SeasonFormValues) {
  const tz = safeTimezone(values.timezone);
  return {
    ...values,
    registration_opens_at: dateToWire(values.registration_opens_at, tz),
    registration_closes_at: dateToWire(values.registration_closes_at, tz),
    roster_lock_at: dateToWire(values.roster_lock_at, tz),
    season_starts_at: dateToWire(values.season_starts_at, tz),
    match_time: `${values.match_time}:00`,
    timezone: tz,
  };
}

export type SeasonCreateBody = Omit<
  SeasonCreate,
  'tiebreakers' | 'template_id'
> & { template_id?: number };

/** Leaves out the tiebreakers, so the server takes them from the template or the format. */
export function toSeasonCreate(
  values: SeasonFormValues,
  templateId?: number,
): SeasonCreateBody {
  const {
    tiebreakers: _tiebreakers,
    template_id,
    ...body
  } = SeasonCreateSchema.parse({
    ...formToWire(values),
    tiebreakers: null,
    template_id: templateId ?? null,
  });
  return template_id === null ? body : { ...body, template_id };
}

export const TEMPLATE_NAME_MAX = 64;
export const TEMPLATE_DESCRIPTION_MAX = 500;

const templateInfoShape = {
  name: z
    .string()
    .trim()
    .min(1, 'Name is required')
    .max(
      TEMPLATE_NAME_MAX,
      `Name must be at most ${TEMPLATE_NAME_MAX} characters`,
    ),
  description: z
    .string()
    .max(
      TEMPLATE_DESCRIPTION_MAX,
      `Description must be at most ${TEMPLATE_DESCRIPTION_MAX} characters`,
    ),
  is_default: z.boolean(),
};

export type TemplateInfoValues = z.infer<z.ZodObject<typeof templateInfoShape>>;

export const SaveAsTemplateFormSchema = z.object({
  ...templateInfoShape,
  notifications_enabled: z.boolean(),
});
export type SaveAsTemplateFormValues = z.infer<typeof SaveAsTemplateFormSchema>;

export const TemplateFormSchema = z
  .object({ ...templateInfoShape, ...seasonConfigShape })
  .superRefine(refineSeasonConfig);
export type TemplateFormValues = z.infer<typeof TemplateFormSchema>;

/**
 * The form has no tiebreakers field and the PUT replaces everything, so the
 * stored list is sent back unless the format changed. Null `notifications`
 * keep the stored ones, or mean the defaults for a new template.
 */
export function toTemplateWrite(
  values: TemplateFormValues,
  template: SeasonTemplateOut | undefined,
  notifications: NotificationConfig | null,
): SeasonTemplateWrite {
  return SeasonTemplateWriteSchema.parse({
    ...values,
    match_time: `${values.match_time}:00`,
    timezone: safeTimezone(values.timezone),
    tiebreakers:
      template && template.format === values.format
        ? template.tiebreakers
        : null,
    notifications,
  });
}

export const SeasonUpdatePatchSchema = SeasonUpdateSchema.partial();
export type SeasonUpdatePatch = z.infer<typeof SeasonUpdatePatchSchema>;

/** Only the fields that differ from the stored season, so frozen fields are never sent. */
export function toSeasonUpdate(
  values: SeasonFormValues,
  season: SeasonDetail,
): SeasonUpdatePatch {
  const wire = formToWire(values);
  const patch: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(wire)) {
    const stored = season[key as keyof SeasonDetail];
    const same =
      SEASON_DATE_FIELDS.includes(key as SeasonDateField) &&
      typeof value === 'string' &&
      typeof stored === 'string'
        ? Date.parse(value) === Date.parse(stored)
        : value === stored;
    if (!same) patch[key] = value;
  }
  return SeasonUpdatePatchSchema.parse(patch);
}

export const TEAM_NAME_MAX = 64;
export type MemberRole = MemberRefWithRole['role'];

/** The reference form the picker's mode implies: a pk in search mode, the Discord username in exact mode. */
export function toMemberRef(
  user: Pick<UserSlimOut, 'pk' | 'username'>,
  mode: EligibleUsersOut['mode'],
): MemberRef {
  return mode === 'search'
    ? { user_id: user.pk, discord_username: null }
    : { user_id: null, discord_username: user.username };
}
