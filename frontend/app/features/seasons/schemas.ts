import { z } from 'zod';
import {
  SeasonMatchOutSchema,
  SeasonTeamOutSchema,
  type SeasonDetail,
  type SeasonMatchOut,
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
