import { z } from 'zod';
import { localToUTC, utcToLocalInput } from '~/components/events/schemas';
import {
  SeasonCreateSchema,
  SeasonMatchOutSchema,
  SeasonTeamOutSchema,
  SeasonUpdateSchema,
  type EligibleUsersOut,
  type MemberRef,
  type MemberRefWithRole,
  type SeasonCreate,
  type SeasonDetail,
  type SeasonMatchOut,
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
  })
  .superRefine((v, ctx) => {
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
  });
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

export function seasonFormDefaults(timezone: string): SeasonFormValues {
  return {
    name: '',
    description: '',
    registration_opens_at: '',
    registration_closes_at: '',
    roster_lock_at: '',
    season_starts_at: '',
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
    roster_min: season.roster_min,
    roster_max: season.roster_max,
    team_mmr_total_cap: season.team_mmr_total_cap,
    player_mmr_cap: season.player_mmr_cap,
    format: season.format,
    swiss_rounds: season.swiss_rounds,
    match_best_of: season.match_best_of,
    points_model: season.points_model,
    match_weekday: season.match_weekday,
    match_time: season.match_time.slice(0, 5),
    timezone: tz,
    reschedule_window_days: season.reschedule_window_days,
    playoff_size: season.playoff_size,
    playoff_best_of: season.playoff_best_of,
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

export function toSeasonCreate(values: SeasonFormValues): SeasonCreate {
  return SeasonCreateSchema.parse({
    ...formToWire(values),
    tiebreakers: null,
    template_id: null,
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
