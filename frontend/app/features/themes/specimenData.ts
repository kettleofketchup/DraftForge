import type { Edge, Node } from '@xyflow/react';

import type { MatchNodeData } from '~/components/bracket/types';
import {
  DOTA_PRESENTATION,
  type HeroDraftPresentation,
} from '~/components/herodraft/presentation';
import type { DraftTeam, HeroDraft } from '~/components/herodraft/types';
import type { DraftClockBarProps } from '~/components/teamdraft/timer/DraftClockBar';
import type { TeamType } from '~/components/tournament/types';
import type { UserType } from '~/components/user/types';

const AT = '2026-01-15T18:00:00Z';

/** Inline, so that a sample player never asks an avatar service for a picture. */
const avatar = (letter: string): string =>
  `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><rect width="40" height="40" fill="gray"/><text x="20" y="27" font-family="sans-serif" font-size="20" text-anchor="middle" fill="white">${letter}</text></svg>`,
  )}`;

// Negative keys never match a cached player.
function player(
  pk: number,
  nickname: string,
  mmr: number,
  positions: UserType['positions'],
): UserType {
  return {
    pk: -pk,
    username: `sample-${pk}`,
    nickname,
    avatar: null,
    avatarUrl: avatar(nickname.charAt(0)),
    discordId: null,
    mmr,
    positions,
  } as UserType;
}

const ranks = (
  carry: number,
  mid: number,
  offlane: number,
  soft_support: number,
  hard_support: number,
): UserType['positions'] => ({
  carry,
  mid,
  offlane,
  soft_support,
  hard_support,
});

export const PLAYERS: UserType[] = [
  player(1, 'Quillon', 7120, ranks(1, 2, 0, 0, 0)),
  player(2, 'Верховный Главнокомандующий Обороны', 6340, ranks(0, 0, 1, 2, 0)),
  player(3, 'Marrow & Moss', 5485, ranks(0, 1, 2, 0, 0)),
  player(4, 'Tin Lantern', 4210, ranks(0, 0, 0, 2, 1)),
];

const LONG_TEAM = 'Extraordinarily Long Championship Team Name';

const team = (pk: number, name: string): TeamType =>
  ({
    pk: -pk,
    name,
    date: null,
    members: [],
    captain: null,
  }) as unknown as TeamType;

const LANTERNS = team(1, 'Paper Lanterns');
const LONG = team(2, LONG_TEAM);
const HOLLOW = team(3, 'Hollow Crown');
const SALT = team(4, 'Salt & Iron');

export const CLOCK: DraftClockBarProps = {
  countdown: {
    kind: 'armed',
    graceRemainingMs: 24_000,
    reserveByTeamId: { 1: 90_000, 2: 45_000 },
    resumingRemainingMs: 0,
    expired: false,
  },
  timerEnabled: true,
  clockArmed: true,
  draftStatus: 'drafting',
  activeTeamPk: 1,
  teams: [
    { teamPk: 1, teamName: 'One', captain: PLAYERS[0], isConnected: true },
    { teamPk: 2, teamName: 'Two', captain: PLAYERS[1], isConnected: true },
  ],
  isMyTurn: true,
  canControl: false,
  isStaff: false,
  reserveTotalMs: 120_000,
  onPause: async () => {},
  onStartClock: async () => {},
};

const HEROES = [
  'Ashwarden',
  'Glasswing',
  'Old Mother Reed',
  'Vane',
  'The Tollkeeper',
  'Brackish',
].map((name, i) => ({
  id: i + 1,
  name,
  iconUrl: null,
  portraitUrl: null,
  groupId: 'all',
}));

/** Invented heroes on the real side colours. */
export const PRESENTATION: HeroDraftPresentation = {
  ...DOTA_PRESENTATION,
  catalog: {
    key: 'specimen',
    heroes: HEROES,
    groups: [],
    getHero: (id) => HEROES.find((hero) => hero.id === id),
    matchesSearch: () => true,
  },
};

const draftTeam = (id: number, name: string, radiant: boolean): DraftTeam => ({
  id,
  tournament_team: id,
  captain: null,
  team_name: name,
  members: [],
  is_first_pick: radiant,
  is_radiant: radiant,
  reserve_time_remaining: 0,
  is_ready: true,
  is_connected: true,
});

// All completed: DraftPanel scrolls the page to an active round.
export const HERO_DRAFT: HeroDraft = {
  id: -1,
  game: -1,
  state: 'completed',
  roll_winner: null,
  draft_teams: [
    draftTeam(1, 'Paper Lanterns', true),
    draftTeam(2, LONG_TEAM, false),
  ],
  rounds: (['ban', 'ban', 'pick', 'pick', 'ban', 'pick'] as const).map(
    (action_type, i) => ({
      id: i + 1,
      round_number: i + 1,
      action_type,
      hero_id: i + 1,
      state: 'completed',
      grace_time_ms: 0,
      started_at: AT,
      completed_at: AT,
      draft_team: (i % 2) + 1,
      team_name: null,
    }),
  ),
  current_round: null,
  timer_enabled: true,
  created_at: AT,
  updated_at: AT,
};

const match = (
  id: string,
  x: number,
  y: number,
  data: Partial<MatchNodeData>,
): Node => ({
  id,
  type: 'match',
  position: { x, y },
  data: {
    id,
    round: 1,
    position: 0,
    bracketType: 'winners',
    eliminationType: 'double',
    status: 'pending',
    ...data,
  },
});

export const BRACKET_NODES: Node[] = [
  match('w-1', 0, 0, {
    radiantTeam: LANTERNS,
    direTeam: HOLLOW,
    radiantScore: 2,
    direScore: 1,
    winner: 'radiant',
    status: 'completed',
  }),
  match('w-2', 0, 170, {
    position: 1,
    radiantTeam: SALT,
    direTeam: LONG,
    status: 'live',
  }),
  match('w-3', 300, 85, { round: 2, radiantTeam: LANTERNS }),
];

export const BRACKET_EDGES: Edge[] = [
  { source: 'w-1', data: { isWinnerPath: true } },
  { source: 'w-2', data: {} },
].map((edge) => ({
  ...edge,
  id: `${edge.source}-w-3`,
  type: 'bracket',
  target: 'w-3',
}));
