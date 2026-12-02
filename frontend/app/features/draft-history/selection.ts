import { DisplayName } from '~/components/user/avatar';
import {
  pinnedReference,
  withPeople,
  type PinnedTeamReference,
  type TeamHistorySelection,
  type TeamState,
  type TeamStateEnvelope,
  type TeamStatePeople,
  type TeamViewReference,
} from '~/features/team-states/schemas';
import { formatRating } from '~/features/team-states/view';
import type { UserRef } from '~/lib/userDisplayName';
import { HISTORY_PAGE_SIZE } from './api';
import type {
  CachedCheckpointDetail,
  CheckpointRound,
  DraftCheckpoint,
  HistoryAvailability,
  PageCheckpoint,
  PoolBasis,
} from './schemas';

export const MAX_TEAM_SIZE = 5;

/** Which draft the selection belongs to; a selection never applies to another tournament or draft. */
export interface DraftHistoryPin {
  tournamentId: number;
  draftId: number;
  runId: string | null;
  pickNumber: number | null;
  selection: TeamHistorySelection;
}

export type UnavailableReason = 'unavailable_pre_capture' | 'not_readable';

export type DraftDisplayContext =
  | { mode: 'live'; tournamentId: number | null }
  | {
      mode: 'pinned';
      checkpoint: DraftCheckpoint;
      states: Record<string, TeamState>;
      people: TeamStatePeople;
    }
  | {
      mode: 'unavailable';
      reason: UnavailableReason;
      pickNumber: number | null;
    }
  | { mode: 'loading' };

export type PinnedContext = Extract<DraftDisplayContext, { mode: 'pinned' }>;

export function boundPin(
  pin: DraftHistoryPin | null,
  tournamentId: number | null | undefined,
  draftId: number | null | undefined,
): DraftHistoryPin | null {
  if (!pin || pin.selection.mode === 'live') return null;
  if (pin.tournamentId !== tournamentId || pin.draftId !== draftId) return null;
  return pin;
}

export function resolveDisplayContext(args: {
  pin: DraftHistoryPin | null;
  tournamentId: number | null | undefined;
  draftId: number | null | undefined;
  detail: CachedCheckpointDetail | null | undefined;
}): DraftDisplayContext {
  const pin = boundPin(args.pin, args.tournamentId, args.draftId);
  if (!pin) return { mode: 'live', tournamentId: args.tournamentId ?? null };
  const selection = pin.selection;
  if (selection.mode === 'unavailable') {
    return {
      mode: 'unavailable',
      reason: selection.reason,
      pickNumber: pin.pickNumber,
    };
  }
  if (selection.mode !== 'pinned') {
    return { mode: 'live', tournamentId: args.tournamentId ?? null };
  }
  if (args.detail === undefined) return { mode: 'loading' };
  const checkpoint = args.detail?.checkpoint;
  if (
    !checkpoint ||
    checkpoint.id !== selection.checkpointId ||
    (pin.runId != null && checkpoint.run_id !== pin.runId)
  ) {
    return {
      mode: 'unavailable',
      reason: 'not_readable',
      pickNumber: pin.pickNumber,
    };
  }
  const states: Record<string, TeamState> = {};
  for (const stateId of Object.values(checkpoint.team_states)) {
    const envelope = stateId ? args.detail!.states[stateId] : undefined;
    if (stateId && envelope)
      states[stateId] = withPeople(envelope, args.detail!.people);
  }
  return { mode: 'pinned', checkpoint, states, people: args.detail!.people };
}

/** The recorded state of one team identity at the checkpoint, or null when absent or unreadable. */
export function pinnedTeamFor(
  context: DraftDisplayContext,
  teamId: number | null | undefined,
): PinnedTeamReference | null {
  if (context.mode !== 'pinned' || teamId == null) return null;
  const stateId = context.checkpoint.team_states[String(teamId)];
  const state = stateId ? context.states[stateId] : undefined;
  return state ? pinnedReference(state) : null;
}

/** Live teams by ID, or every readable recorded team in recorded draft order. */
export function selectDraftTeams(
  context: DraftDisplayContext,
  liveTeams: ReadonlyArray<{ pk?: number | null }> = [],
): TeamViewReference[] {
  if (context.mode === 'live') {
    return liveTeams
      .filter((t): t is { pk: number } => t.pk != null)
      .map((t) => ({ mode: 'live', teamId: t.pk }));
  }
  if (context.mode !== 'pinned') return [];
  return Object.keys(context.checkpoint.team_states)
    .map((teamId) => pinnedTeamFor(context, Number(teamId)))
    .filter((ref): ref is PinnedTeamReference => ref !== null)
    .sort((a, b) => {
      const ao = a.state.payload.draft_order ?? Number.MAX_SAFE_INTEGER;
      const bo = b.state.payload.draft_order ?? Number.MAX_SAFE_INTEGER;
      return ao - bo || a.state.team_identity_id - b.state.team_identity_id;
    });
}

export function unreadableTeamIds(checkpoint: DraftCheckpoint): number[] {
  return Object.entries(checkpoint.team_states)
    .filter(([, stateId]) => stateId === null)
    .map(([teamId]) => Number(teamId))
    .sort((a, b) => a - b);
}

type LiveRound = {
  pk?: number | null;
  pick_number?: number | null;
  committed_checkpoint_id?: string | null;
  history_availability?: HistoryAvailability;
};

/** What viewing a round means: after its committed pick, explicitly unavailable, or live. */
export function selectionForRound(
  round: LiveRound | null | undefined,
  latestRoundPk: number | null | undefined,
): TeamHistorySelection {
  if (!round || round.pk == null || round.pk === latestRoundPk)
    return { mode: 'live' };
  if (round.committed_checkpoint_id)
    return { mode: 'pinned', checkpointId: round.committed_checkpoint_id };
  if (round.history_availability === 'unavailable_pre_capture')
    return { mode: 'unavailable', reason: 'unavailable_pre_capture' };
  return { mode: 'live' };
}

/** History pages hold contiguous sequences, so the page holding a sequence is computable. */
export function pageCursorFor(
  sequence: number,
  pageSize = HISTORY_PAGE_SIZE,
): number {
  return Math.floor((Math.max(sequence, 1) - 1) / pageSize) * pageSize;
}

export function supersededIds(
  checkpoints: ReadonlyArray<DraftCheckpoint>,
): Set<string> {
  return new Set(
    checkpoints
      .map((c) => c.superseded_checkpoint_id)
      .filter((id): id is string => id != null),
  );
}

/** The run's earliest committed pick, else its initialized checkpoint. */
export function firstRecordedCheckpoint(
  checkpoints: ReadonlyArray<PageCheckpoint>,
): PageCheckpoint | undefined {
  const earliest = (kind: PageCheckpoint['kind']) =>
    checkpoints
      .filter((c) => c.kind === kind)
      .sort((a, b) => a.sequence - b.sequence)[0];
  return earliest('pick_committed') ?? earliest('initialized');
}

export function checkpointLabel(
  checkpoint: DraftCheckpoint,
  superseded: ReadonlySet<string> = new Set(),
): string {
  const pick = `Pick ${checkpoint.pick_number ?? '?'}`;
  let label: string;
  switch (checkpoint.kind) {
    case 'initialized':
      label = 'Draft started';
      break;
    case 'roster_rebuilt':
      label = 'Rosters rebuilt';
      break;
    case 'pick_undone':
      label = `${pick} — undone`;
      break;
    case 'pick_skipped':
      label = `${pick} — skipped`;
      break;
    default:
      label = `${pick} — after pick`;
      if (checkpoint.superseded_checkpoint_id) label += ' (re-pick)';
  }
  if (superseded.has(checkpoint.id)) label += ' · superseded';
  return label;
}

export function personRef(
  people: TeamStatePeople,
  pk: number | null | undefined,
): (UserRef & { pk: number }) | null {
  if (pk == null) return null;
  const person = people[String(pk)];
  if (person?.available !== true) return { pk };
  return {
    pk,
    username: person.username,
    nickname: person.nickname,
    avatar: person.avatar,
    discordId: person.discordId,
    discordNickname: person.discordNickname,
    avatarUrl: person.avatarUrl,
  };
}

export function personName(
  people: TeamStatePeople,
  pk: number | null | undefined,
): string {
  if (pk == null) return 'No captain';
  const person = people[String(pk)];
  if (person?.available !== true) return `Player #${pk}`;
  return DisplayName(personRef(people, pk)!);
}

export interface RecordedPick {
  round: CheckpointRound;
  team: PinnedTeamReference | null;
  isThisPick: boolean;
}

/** Snake/normal order from recorded round facts: this pick, then the picks still open at that time. */
export function recordedPickOrder(
  checkpoint: DraftCheckpoint,
  states: Record<string, TeamState>,
  maxPicks: number,
): RecordedPick[] {
  const context: DraftDisplayContext = {
    mode: 'pinned',
    checkpoint,
    states,
    people: {},
  };
  const rounds = [...checkpoint.rounds].sort(
    (a, b) => (a.pick_number ?? 0) - (b.pick_number ?? 0),
  );
  const picks: RecordedPick[] = [];
  for (const round of rounds) {
    if (picks.length >= maxPicks) break;
    const isThisPick =
      checkpoint.round_id != null && round.round_id === checkpoint.round_id;
    const afterThis =
      checkpoint.pick_number == null ||
      (round.pick_number ?? 0) > checkpoint.pick_number;
    if (!isThisPick && !(afterThis && round.choice_id == null)) continue;
    picks.push({
      round,
      team: pinnedTeamFor(context, round.team_id),
      isThisPick,
    });
  }
  return picks;
}

export interface RecordedTeamStatus {
  team: PinnedTeamReference;
  totalMmr: number;
  picksMade: number;
  isMaxed: boolean;
  isPicking: boolean;
  pickOrder: number;
}

/** Shuffle order from frozen totals: lowest recorded total first, full teams last. */
export function recordedShuffleOrder(
  context: Extract<DraftDisplayContext, { mode: 'pinned' }>,
): RecordedTeamStatus[] {
  const checkpoint = context.checkpoint;
  const statuses = selectDraftTeams(context)
    .filter((ref): ref is PinnedTeamReference => ref.mode === 'pinned')
    .map((team) => {
      const payload = team.state.payload;
      const size = new Set([
        ...payload.member_ids,
        ...(payload.captain_id == null ? [] : [payload.captain_id]),
      ]).size;
      return {
        team,
        totalMmr: payload.total_draft_mmr,
        picksMade: checkpoint.rounds.filter(
          (r) =>
            r.choice_id != null && r.team_id === team.state.team_identity_id,
        ).length,
        isMaxed: size >= MAX_TEAM_SIZE,
        isPicking: checkpoint.drafting_team_id === team.state.team_identity_id,
        pickOrder: 0,
      };
    })
    .sort((a, b) => {
      if (a.isMaxed !== b.isMaxed) return a.isMaxed ? 1 : -1;
      return (
        a.totalMmr - b.totalMmr ||
        a.team.state.team_identity_id - b.team.state.team_identity_id
      );
    });
  let order = 0;
  for (const status of statuses)
    status.pickOrder = status.isMaxed ? 0 : ++order;
  return statuses;
}

export interface RecordedPoolRow {
  userId: number;
  name: string;
  available: boolean;
  draftMmr: number;
  rating: string;
  picked: boolean;
}

export type RecordedPoolView =
  | {
      status: 'recorded';
      basis: PoolBasis;
      organizationId: number | null;
      leagueId: number | null;
      rows: RecordedPoolRow[];
    }
  | { status: 'loading' }
  | { status: 'not_recorded' };

/** The frozen available pool, highest recorded rating first; loading while only a page summary is cached. */
export function recordedPool(context: PinnedContext): RecordedPoolView {
  const pool = context.checkpoint.available_pool;
  if (pool.status === 'not_recorded') return { status: 'not_recorded' };
  if (pool.status === 'recorded_summary') return { status: 'loading' };
  const { organization_id: organizationId, league_id: leagueId } =
    pool.rating_context;
  const rows = pool.players.map((player) => ({
    userId: player.user_id,
    name: personName(context.people, player.user_id),
    available: context.people[String(player.user_id)]?.available === true,
    draftMmr: player.draft_mmr,
    rating: organizationId == null ? 'N/A' : formatRating(player.draft_mmr),
    picked: player.user_id === context.checkpoint.choice_id,
  }));
  rows.sort(
    (a, b) =>
      b.draftMmr - a.draftMmr ||
      a.name.localeCompare(b.name) ||
      a.userId - b.userId,
  );
  return {
    status: 'recorded',
    basis: pool.basis,
    organizationId,
    leagueId,
    rows,
  };
}

export interface RecordedPickLogRow {
  pickNumber: number;
  phase: number;
  teamId: number | null;
  teamName: string;
  captainId: number | null;
  choiceId: number;
  wasTie: boolean;
  checkpointId: string | null;
  current: boolean;
}

function recordedTeamName(
  checkpoint: DraftCheckpoint,
  states: Record<string, TeamStateEnvelope>,
  people: TeamStatePeople,
  teamId: number | null,
): string {
  if (teamId == null) return 'No team';
  const stateId = checkpoint.team_states[String(teamId)];
  const payload = stateId ? states[stateId]?.payload : undefined;
  if (!payload) return `Team #${teamId}`;
  if (payload.name.trim()) return payload.name;
  return payload.captain_id == null
    ? 'Team'
    : `${personName(people, payload.captain_id)}'s Team`;
}

/** Picks made by this checkpoint, in pick order, each linked to its own committed checkpoint when recorded. */
export function recordedPickLog(
  checkpoint: DraftCheckpoint,
  states: Record<string, TeamStateEnvelope>,
  people: TeamStatePeople,
): RecordedPickLogRow[] {
  return checkpoint.rounds
    .filter(
      (round): round is CheckpointRound & { choice_id: number } =>
        round.choice_id != null,
    )
    .sort((a, b) => (a.pick_number ?? 0) - (b.pick_number ?? 0))
    .map((round) => ({
      pickNumber: round.pick_number ?? 0,
      phase: round.pick_phase ?? 0,
      teamId: round.team_id,
      teamName: recordedTeamName(checkpoint, states, people, round.team_id),
      captainId: round.captain_id,
      choiceId: round.choice_id,
      wasTie: round.was_tie,
      checkpointId: round.committed_checkpoint_id,
      current:
        checkpoint.round_id != null && round.round_id === checkpoint.round_id,
    }));
}
