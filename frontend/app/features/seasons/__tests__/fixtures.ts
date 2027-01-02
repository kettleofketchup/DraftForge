import type { DiscordChannel, DiscordRole } from '~/components/api/api';
import type {
  EligibleUserOut,
  MemberOut,
  MessageConfig,
  NoticeProblem,
  NotificationCatalogItem,
  NotificationConfig,
  NotificationOptionsOut,
  SeasonDetail,
  SeasonListItem,
  SeasonListOut,
  SeasonMatchOut,
  SeasonTeamOut,
  SeasonTemplateOut,
  StandingsOut,
  StandingsRowOut,
  TeamSlimOut,
  UserSlimOut,
} from '../schemas';

export function userSlim(
  pk: number,
  over: Partial<UserSlimOut> = {},
): UserSlimOut {
  return {
    pk,
    username: `user${pk}`,
    nickname: null,
    avatar: null,
    avatarUrl: null,
    discordId: null,
    discordNickname: null,
    ...over,
  };
}

export function eligibleUser(
  pk: number,
  over: Partial<EligibleUserOut> = {},
): EligibleUserOut {
  return { ...userSlim(pk), league_mmr: null, ...over };
}

export function seasonDetail(over: Partial<SeasonDetail> = {}): SeasonDetail {
  return {
    pk: 7,
    league_id: 3,
    number: 2,
    name: 'Season 2',
    description: '',
    status: 'regular_season',
    registration_opens_at: '2026-11-01T18:00:00Z',
    registration_closes_at: '2026-11-20T18:00:00Z',
    roster_lock_at: '2026-11-25T18:00:00Z',
    season_starts_at: '2026-12-01T00:00:00Z',
    roster_min: 5,
    roster_max: 7,
    team_mmr_total_cap: 20000,
    player_mmr_cap: 6500,
    format: 'swiss',
    swiss_rounds: 5,
    match_best_of: 2,
    points_model: 'game_points',
    tiebreakers: [
      'head_to_head',
      'game_diff',
      'buchholz_or_sb',
      'coin_flip_seed',
    ],
    match_weekday: 0,
    match_time: '19:00:00',
    timezone: 'America/New_York',
    reschedule_window_days: 3,
    playoff_size: 4,
    playoff_best_of: 3,
    divisions: [
      {
        pk: 11,
        name: 'Main',
        order: 0,
        is_default: true,
        team_mmr_total_cap: null,
        player_mmr_cap: null,
      },
    ],
    team_count: 6,
    current_round: 2,
    viewer: {
      pk: null,
      can_manage: false,
      can_staff: false,
      team_id: null,
      is_captain: false,
      can_register: false,
      roster_locked: true,
    },
    ...over,
  };
}

export function seasonListItem(
  over: Partial<SeasonListItem> = {},
): SeasonListItem {
  return {
    pk: 7,
    number: 2,
    name: 'Season 2',
    status: 'regular_season',
    registration_closes_at: '2026-11-20T18:00:00Z',
    season_starts_at: '2026-12-01T00:00:00Z',
    format: 'swiss',
    team_count: 6,
    current_round: 2,
    total_regular_rounds: 5,
    viewer_can_register: false,
    champion: null,
    ...over,
  };
}

export function seasonList(
  results: SeasonListItem[],
  canManage = false,
): SeasonListOut {
  return { viewer: { can_manage: canManage }, results };
}

export function teamSlim(
  pk: number,
  over: Partial<TeamSlimOut> = {},
): TeamSlimOut {
  return { pk, name: `Team ${pk}`, status: 'approved', ...over };
}

export function member(
  pk: number | null,
  over: Partial<MemberOut> = {},
): MemberOut {
  return {
    user: pk === null ? null : userSlim(pk),
    role: 'player',
    league_mmr: null,
    is_league_member: null,
    ...over,
  };
}

export function seasonTeam(
  pk: number,
  over: Partial<SeasonTeamOut> = {},
): SeasonTeamOut {
  return {
    pk,
    name: `Team ${pk}`,
    status: 'approved',
    status_reason: '',
    division_id: 11,
    seed: null,
    captain: userSlim(pk * 10),
    members: [member(pk * 10), member(pk * 10 + 1)],
    team_mmr_total_cap: null,
    player_mmr_cap: null,
    total_mmr: null,
    average_mmr: null,
    max_member_mmr: null,
    mmr_unknown_count: null,
    registered_at: '2026-11-05T12:00:00Z',
    ...over,
  };
}

const NO_ACTIONS = {
  can_staff: false,
  can_report: false,
  can_respond: false,
  can_propose_reschedule: false,
  can_respond_reschedule: false,
  can_withdraw_reschedule: false,
};

export function seasonMatch(
  pk: number,
  over: Partial<SeasonMatchOut> = {},
): SeasonMatchOut {
  return {
    pk,
    stage: 'regular',
    round: 1,
    position: 1,
    division_id: 11,
    best_of: 2,
    team_a: teamSlim(1),
    team_b: teamSlim(2),
    scheduled_at: '2026-12-07T00:00:00Z',
    default_slot_at: '2026-12-07T00:00:00Z',
    status: 'scheduled',
    team_a_wins: 0,
    team_b_wins: 0,
    winner_id: null,
    forfeit_by_id: null,
    double_forfeit: false,
    games: [],
    reported_games: null,
    pending_reschedule: null,
    reported_by_team_id: null,
    report_response: null,
    report_dispute_reason: null,
    viewer: NO_ACTIONS,
    ...over,
  };
}

export function standingsRow(
  rank: number,
  over: Partial<StandingsRowOut> = {},
): StandingsRowOut {
  return {
    rank,
    team: teamSlim(rank),
    withdrawn: false,
    played: 2,
    wins: 1,
    draws: 1,
    losses: 0,
    game_wins: 3,
    game_losses: 1,
    game_diff: 2,
    points: 3,
    byes: 0,
    tiebreak: { head_to_head: 1, game_diff: 2, buchholz_or_sb: 4.5 },
    ...over,
  };
}

export function standings(rows: StandingsRowOut[]): StandingsOut {
  return { divisions: [{ division_id: 11, rows }] };
}

const MESSAGE_LABELS = {
  'season.team_approved': 'Team approved',
  'season.team_rejected': 'Team rejected',
  'season.result_review': 'Result reported',
  'season.reschedule_proposed': 'New time proposed',
  'season.reschedule_declined': 'New time declined',
  'season.match_time_changed': 'Match time changed',
  'season.roster_added': 'Added to a roster',
  'season.roster_removed': 'Removed from a roster',
  'season.match_reminder': 'Match reminder',
  'season.registration_open': 'Registration open',
  'season.round_posted': 'New matches',
  'season.results_posted': 'Results',
  'season.bracket_posted': 'Playoff bracket',
  'season.champion_posted': 'Champion',
} as const;

export const MESSAGE_KEYS = Object.keys(
  MESSAGE_LABELS,
) as NotificationCatalogItem['key'][];

export const POST_KEYS = [
  'season.registration_open',
  'season.round_posted',
  'season.results_posted',
  'season.bracket_posted',
  'season.champion_posted',
] as const;

const POST_OPTIONS: NotificationCatalogItem['options'] = [
  'channel',
  'role',
  'text',
];

const OPTIONS: Partial<
  Record<NotificationCatalogItem['key'], NotificationCatalogItem['options']>
> = {
  'season.match_time_changed': ['recipients', 'text'],
  'season.match_reminder': [
    'recipients',
    'delivery',
    'channel',
    'role',
    'lead_minutes',
    'text',
  ],
  ...Object.fromEntries(POST_KEYS.map((key) => [key, POST_OPTIONS])),
};

export function catalogItem(
  key: NotificationCatalogItem['key'],
  over: Partial<NotificationCatalogItem> = {},
): NotificationCatalogItem {
  return {
    key,
    label: MESSAGE_LABELS[key],
    description: '',
    group: OPTIONS[key] === POST_OPTIONS ? 'season_posts' : 'season_actions',
    mutable: false,
    options: OPTIONS[key] ?? ['text'],
    placeholders: /^season\.(team|roster)_/.test(key)
      ? ['season', 'league', 'team']
      : ['season', 'league', 'match', 'match_time', 'round'],
    ...over,
  };
}

export const CATALOG = MESSAGE_KEYS.map((key) => catalogItem(key));

/** One message at its defaults. */
export function messageConfig(
  key: MessageConfig['key'],
  over: Partial<MessageConfig> = {},
): MessageConfig {
  const has = (option: NotificationCatalogItem['options'][number]) =>
    OPTIONS[key]?.includes(option) ?? false;
  return {
    key,
    enabled: true,
    custom_text: '',
    recipients: has('recipients') ? 'roster' : null,
    lead_minutes: has('lead_minutes') ? [1440] : null,
    delivery: has('delivery') ? 'dm' : null,
    channel_id: null,
    mention_role_id: null,
    ...over,
  };
}

/** Every message on, except the keys in `off`. */
export function notificationConfig(
  over: Partial<NotificationConfig> = {},
  off: NotificationCatalogItem['key'][] = [],
): NotificationConfig {
  return {
    schema_version: 1,
    enabled: true,
    channel_id: null,
    messages: MESSAGE_KEYS.map((key) =>
      messageConfig(key, { enabled: !off.includes(key) }),
    ),
    ...over,
  };
}

export function notificationOptions(
  over: Partial<NotificationOptionsOut> = {},
): NotificationOptionsOut {
  return {
    catalog: CATALOG,
    defaults: notificationConfig(),
    discord_linked: true,
    ...over,
  };
}

export const CHANNEL: DiscordChannel = {
  id: '11111111111111111',
  name: 'league-news',
  type: 0,
  type_label: 'text',
};
export const OTHER_CHANNEL: DiscordChannel = {
  ...CHANNEL,
  id: '22222222222222222',
  name: 'matches',
};
export const ROLE: DiscordRole = {
  id: '33333333333333333',
  name: 'Players',
  color: 0,
  mentionable: true,
  position: 1,
};

export function noticeProblem(
  over: Partial<NoticeProblem> = {},
): NoticeProblem {
  return {
    message_key: 'season.match_reminder',
    reason: 'failed',
    at: '2026-10-01T18:00:00Z',
    ...over,
  };
}

export function seasonTemplate(
  pk: number,
  over: Partial<SeasonTemplateOut> = {},
): SeasonTemplateOut {
  return {
    pk,
    league_id: 3,
    name: `Template ${pk}`,
    description: '',
    is_default: false,
    created_at: '2026-10-01T18:00:00Z',
    updated_at: '2026-10-01T18:00:00Z',
    roster_min: 6,
    roster_max: 9,
    team_mmr_total_cap: 30000,
    player_mmr_cap: null,
    format: 'swiss',
    swiss_rounds: 5,
    match_best_of: 2,
    points_model: 'three_one_zero',
    tiebreakers: ['coin_flip_seed', 'game_wins'],
    match_weekday: 6,
    match_time: '20:30:00',
    timezone: 'Europe/Berlin',
    reschedule_window_days: 5,
    playoff_size: 4,
    playoff_best_of: 5,
    notifications: notificationConfig(),
    ...over,
  };
}
