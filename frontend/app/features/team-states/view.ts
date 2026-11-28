import type { TeamType } from '~/components/tournament/types';
import { DisplayName } from '~/components/user/avatar';
import type { UserRef } from '~/lib/userDisplayName';
import type {
  PinnedTeamReference,
  TeamState,
  TeamStatePayload,
} from './schemas';

/** A person in a recorded state: frozen slot and rating, current name and avatar. */
export interface PinnedPerson {
  pk: number;
  available: boolean;
  user: UserRef & { pk: number };
  rating: number | null;
  isCaptain: boolean;
  isDeputy: boolean;
}

export interface PinnedDisplayTeam {
  viewMode: 'pinned';
  stateId: string;
  source: TeamState;
  teamIdentityId: number;
  revision: number;
  recordedAt: string;
  name: string;
  captain: PinnedPerson | null;
  deputy: PinnedPerson | null;
  /** Rated rows (captain and members), highest recorded rating first. */
  roster: PinnedPerson[];
  dropins: PinnedPerson[];
  lefts: PinnedPerson[];
  draftOrder: number | null;
  points: number;
  placement: number | null;
  ratingContext: TeamStatePayload['rating_context'];
  /** Null when the state has no rating organization. */
  totalDraftMmr: number | null;
  averageDraftMmr: number | null;
}

export type TeamDetailTarget =
  | { mode: 'live'; team: TeamType }
  | PinnedTeamReference;

export function isPinnedReference(
  value: TeamType | PinnedTeamReference,
): value is PinnedTeamReference {
  return (value as PinnedTeamReference).mode === 'pinned';
}

export function toTeamDetailTarget(
  value: TeamType | PinnedTeamReference,
): TeamDetailTarget {
  return isPinnedReference(value) ? value : { mode: 'live', team: value };
}

export function toDisplayTeam(state: TeamState): PinnedDisplayTeam {
  const payload = state.payload;
  const rated = payload.rating_context.organization_id != null;
  const person = (pk: number, withRating: boolean): PinnedPerson => {
    const hydrated = state.people[String(pk)];
    const user: PinnedPerson['user'] =
      hydrated?.available === true
        ? {
            pk,
            username: hydrated.username,
            nickname: hydrated.nickname,
            avatar: hydrated.avatar,
            discordId: hydrated.discordId,
            discordNickname: hydrated.discordNickname,
            avatarUrl: hydrated.avatarUrl,
          }
        : { pk };
    const value = payload.draft_mmr_by_user_id[String(pk)];
    return {
      pk,
      available: hydrated?.available === true,
      user,
      rating: withRating && rated && value !== undefined ? value : null,
      isCaptain: pk === payload.captain_id,
      isDeputy: pk === payload.deputy_captain_id,
    };
  };
  const rosterIds = [
    ...new Set([
      ...(payload.captain_id == null ? [] : [payload.captain_id]),
      ...payload.member_ids,
    ]),
  ];
  const ratingOf = (pk: number): number =>
    payload.draft_mmr_by_user_id[String(pk)] ?? 0;
  const roster = rosterIds
    .sort((a, b) => ratingOf(b) - ratingOf(a) || a - b)
    .map((pk) => person(pk, true));
  const byPk = new Map(roster.map((p) => [p.pk, p]));
  const lookup = (pk: number | null): PinnedPerson | null =>
    pk == null ? null : (byPk.get(pk) ?? person(pk, false));
  const total = rated ? payload.total_draft_mmr : null;
  return {
    viewMode: 'pinned',
    stateId: state.id,
    source: state,
    teamIdentityId: state.team_identity_id,
    revision: state.revision,
    recordedAt: state.recorded_at,
    name: payload.name,
    captain: lookup(payload.captain_id),
    deputy: lookup(payload.deputy_captain_id),
    roster,
    dropins: payload.dropin_ids.map((pk) => person(pk, false)),
    lefts: payload.left_ids.map((pk) => person(pk, false)),
    draftOrder: payload.draft_order,
    points: payload.points,
    placement: payload.placement,
    ratingContext: payload.rating_context,
    totalDraftMmr: total,
    averageDraftMmr:
      total == null || roster.length === 0
        ? null
        : Math.round(total / roster.length),
  };
}

export function personLabel(person: PinnedPerson, maxLength?: number): string {
  return person.available
    ? DisplayName(person.user, maxLength)
    : `Player #${person.pk}`;
}

export function pinnedTeamName(team: PinnedDisplayTeam): string {
  if (team.name.trim()) return team.name;
  return team.captain ? `${personLabel(team.captain)}'s Team` : 'Team';
}

export function formatRating(value: number | null): string {
  return value == null ? 'N/A' : value.toLocaleString();
}
