import { DAY_LABELS } from '~/components/events/schemas';
import type {
  MatchStatus,
  SeasonDetail,
  SeasonFormat,
  SeasonListItem,
  SeasonStatus,
  SeasonTeamOut,
  SeasonTemplateOut,
  Tiebreaker,
} from './schemas';
import { toDate } from './schemas';

export const SEASON_STATUS_LABELS: Record<SeasonStatus, string> = {
  draft: 'Draft',
  registration_open: 'Registration open',
  registration_closed: 'Registration closed',
  regular_season: 'Regular season',
  playoffs: 'Playoffs',
  completed: 'Completed',
  cancelled: 'Cancelled',
};

export const TEAM_STATUS_LABELS: Record<SeasonTeamOut['status'], string> = {
  pending: 'Pending',
  approved: 'Approved',
  rejected: 'Rejected',
  withdrawn: 'Withdrawn',
};

export const MATCH_STATUS_LABELS: Record<MatchStatus, string> = {
  scheduled: 'Scheduled',
  reported: 'Reported',
  completed: 'Completed',
  forfeit: 'Forfeit',
  cancelled: 'Cancelled',
};

export const FORMAT_LABELS: Record<SeasonFormat, string> = {
  single_round_robin: 'Round robin',
  double_round_robin: 'Double round robin',
  swiss: 'Swiss',
};

export const POINTS_MODEL_LABELS: Record<SeasonDetail['points_model'], string> =
  {
    game_points: 'Game points',
    three_one_zero: '3 / 1 / 0',
  };

export const TIEBREAKER_LABELS: Record<Tiebreaker, string> = {
  head_to_head: 'Head-to-head',
  game_diff: 'Game difference',
  game_wins: 'Game wins',
  buchholz_or_sb: 'Buchholz / Sonneborn-Berger',
  coin_flip_seed: 'Coin flip',
};

/** The Buchholz entry reads by format: Buchholz for Swiss, Sonneborn-Berger otherwise. */
export function tiebreakerLabel(t: Tiebreaker, format: SeasonFormat): string {
  if (t === 'buchholz_or_sb')
    return format === 'swiss' ? 'Buchholz' : 'Sonneborn-Berger';
  return TIEBREAKER_LABELS[t];
}

export function formatDescription(
  season: Pick<SeasonDetail, 'format' | 'swiss_rounds' | 'match_best_of'>,
): string {
  const base =
    season.format === 'swiss' && season.swiss_rounds
      ? `Swiss ${season.swiss_rounds} rounds`
      : FORMAT_LABELS[season.format];
  return `${base}, Bo${season.match_best_of}`;
}

/** "Swiss, 5 rounds, Bo2, top 4" */
export function templateSummary(
  template: Pick<
    SeasonTemplateOut,
    'format' | 'swiss_rounds' | 'match_best_of' | 'playoff_size'
  >,
): string {
  const parts = [FORMAT_LABELS[template.format]];
  if (template.format === 'swiss' && template.swiss_rounds)
    parts.push(
      `${template.swiss_rounds} ${template.swiss_rounds === 1 ? 'round' : 'rounds'}`,
    );
  parts.push(`Bo${template.match_best_of}`);
  if (template.playoff_size > 0) parts.push(`top ${template.playoff_size}`);
  return parts.join(', ');
}

/** "Sun 19:00 (America/New_York)" from the weekly slot in the season timezone. */
export function weeklySlotLabel(
  season: Pick<SeasonDetail, 'match_weekday' | 'match_time' | 'timezone'>,
): string {
  const day = DAY_LABELS[season.match_weekday]?.slice(0, 3) ?? '?';
  return `${day} ${season.match_time.slice(0, 5)} (${season.timezone})`;
}

export function formatDateTime(
  value: string | null | undefined,
  timeZone?: string,
): string {
  const date = toDate(value);
  if (!date) return 'Not set';
  try {
    return new Intl.DateTimeFormat(undefined, {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      timeZone,
      timeZoneName: timeZone ? 'short' : undefined,
    }).format(date);
  } catch {
    return date.toISOString();
  }
}

export function formatDate(value: string | null | undefined): string {
  const date = toDate(value);
  if (!date) return 'Not set';
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
  }).format(date);
}

/** The one-line summary shown on a league's season row. */
export function seasonRowSummary(season: SeasonListItem): string {
  const parts: string[] = [];
  if (
    season.status === 'regular_season' &&
    season.current_round &&
    season.total_regular_rounds
  ) {
    parts.push(
      `Week ${season.current_round} of ${season.total_regular_rounds}`,
    );
  }
  if (season.status === 'registration_open' && season.registration_closes_at)
    parts.push(`closes ${formatDate(season.registration_closes_at)}`);
  if (season.status === 'completed' && season.champion)
    parts.push(`Champion: ${season.champion.name}`);
  parts.push(
    `${season.team_count} ${season.team_count === 1 ? 'team' : 'teams'}`,
  );
  return parts.join(' · ');
}

export function seasonTitle(season: Pick<SeasonListItem, 'name' | 'number'>) {
  return season.name || `Season ${season.number}`;
}

type TeamMmr = Pick<
  SeasonTeamOut,
  'total_mmr' | 'team_mmr_total_cap' | 'max_member_mmr' | 'player_mmr_cap'
>;

/** How far the team total is over its cap; null when not over or unknown. */
export function totalMmrOverBy(team: TeamMmr): number | null {
  if (team.total_mmr === null || team.team_mmr_total_cap === null) return null;
  const over = team.total_mmr - team.team_mmr_total_cap;
  return over > 0 ? over : null;
}

export function playerAboveMmrCap(team: TeamMmr): boolean {
  return (
    team.max_member_mmr !== null &&
    team.player_mmr_cap !== null &&
    team.max_member_mmr > team.player_mmr_cap
  );
}
