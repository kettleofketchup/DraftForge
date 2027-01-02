import { ROSTER_BADGE_SIZE } from '~/components/team/manage/RosterStatusBadge';
import { cn } from '~/lib/utils';
import {
  MATCH_STATUS_LABELS,
  SEASON_STATUS_LABELS,
  TEAM_STATUS_LABELS,
} from './format';
import type { MatchStatus, SeasonStatus, SeasonTeamOut } from './schemas';

export type SeasonTone =
  | 'info'
  | 'success'
  | 'warning'
  | 'error'
  | 'primary'
  | 'muted';

export const TONE_CLASS: Record<SeasonTone, string> = {
  info: 'bg-info/20 text-info border-info/30',
  success: 'bg-success/20 text-success border-success/30',
  warning: 'bg-warning/20 text-warning border-warning/30',
  error: 'bg-error/20 text-error border-error/30',
  primary: 'bg-primary/20 text-primary border-primary/30',
  muted: 'bg-muted text-muted-foreground border-border',
};

export const SEASON_STATUS_TONE: Record<SeasonStatus, SeasonTone> = {
  draft: 'muted',
  registration_open: 'success',
  registration_closed: 'info',
  regular_season: 'primary',
  playoffs: 'primary',
  completed: 'muted',
  cancelled: 'error',
};

export const TEAM_STATUS_TONE: Record<SeasonTeamOut['status'], SeasonTone> = {
  pending: 'warning',
  approved: 'success',
  rejected: 'error',
  withdrawn: 'muted',
};

export type MatchPillStatus = MatchStatus | 'bye';

export const MATCH_STATUS_TONE: Record<MatchPillStatus, SeasonTone> = {
  scheduled: 'info',
  reported: 'warning',
  completed: 'success',
  forfeit: 'error',
  cancelled: 'muted',
  bye: 'muted',
};

const MATCH_PILL_LABELS: Record<MatchPillStatus, string> = {
  ...MATCH_STATUS_LABELS,
  bye: 'Bye',
};

export type ResponseState = 'acknowledged' | 'disputed' | 'none';

export const RESPONSE_LABELS: Record<ResponseState, string> = {
  acknowledged: 'Acknowledged',
  disputed: 'Disputed',
  none: 'Not answered',
};

export const RESPONSE_TONE: Record<ResponseState, SeasonTone> = {
  acknowledged: 'success',
  disputed: 'error',
  none: 'warning',
};

export type SeasonRole =
  | 'viewer_captain'
  | 'substitute'
  | 'roster_locked'
  | 'default_division'
  | 'default_template'
  | 'withdrawn';

export const ROLE_LABELS: Record<SeasonRole, string> = {
  viewer_captain: 'You are captain',
  substitute: 'Substitute',
  roster_locked: 'Roster locked',
  default_division: 'Default',
  default_template: 'Default',
  withdrawn: 'Withdrawn',
};

export const ROLE_TONE: Record<SeasonRole, SeasonTone> = {
  viewer_captain: 'primary',
  substitute: 'info',
  roster_locked: 'muted',
  default_division: 'muted',
  default_template: 'primary',
  withdrawn: 'muted',
};

export type SeasonPill =
  | { kind: 'season'; status: SeasonStatus }
  | { kind: 'team'; status: SeasonTeamOut['status'] }
  | { kind: 'match'; status: MatchPillStatus }
  | { kind: 'response'; status: ResponseState }
  | { kind: 'role'; status: SeasonRole };

const PILL_MAPS: Record<
  SeasonPill['kind'],
  { labels: Record<string, string>; tones: Record<string, SeasonTone> }
> = {
  season: { labels: SEASON_STATUS_LABELS, tones: SEASON_STATUS_TONE },
  team: { labels: TEAM_STATUS_LABELS, tones: TEAM_STATUS_TONE },
  match: { labels: MATCH_PILL_LABELS, tones: MATCH_STATUS_TONE },
  response: { labels: RESPONSE_LABELS, tones: RESPONSE_TONE },
  role: { labels: ROLE_LABELS, tones: ROLE_TONE },
};

export function seasonPill(pill: SeasonPill): {
  label: string;
  className: string;
} {
  const maps = PILL_MAPS[pill.kind];
  const status: string = pill.status;
  const tone =
    maps && Object.hasOwn(maps.tones, status) ? maps.tones[status] : undefined;
  if (!tone) return { label: String(status), className: TONE_CLASS.muted };
  const className = TONE_CLASS[tone];
  return {
    label: maps.labels[status] ?? String(status),
    className:
      pill.kind === 'role' && pill.status === 'substitute'
        ? cn(className, ROSTER_BADGE_SIZE)
        : className,
  };
}
