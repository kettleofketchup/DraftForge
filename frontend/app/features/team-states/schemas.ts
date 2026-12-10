import { z } from 'zod';

const Id = z.number().int().positive();
const IdList = z.array(Id);

// backend/tournament/state_types.py RatingContext
export const RatingContextSchema = z.object({
  organization_id: Id.nullable(),
  league_id: Id.nullable(),
  game_type: z.number().int(),
});

// backend/tournament/state_types.py TeamStatePayload (schema_version 1)
export const TeamStatePayloadSchema = z
  .object({
    name: z.string(),
    captain_id: Id.nullable(),
    deputy_captain_id: Id.nullable(),
    member_ids: IdList,
    dropin_ids: IdList,
    left_ids: IdList,
    league_user_ids: IdList,
    draft_order: z.number().int().nullable(),
    points: z.number().int(),
    placement: z.number().int().nullable(),
    rating_context: RatingContextSchema,
    draft_mmr_by_user_id: z.record(
      z.string().regex(/^\d+$/),
      z.number().int().min(0),
    ),
    total_draft_mmr: z.number().int().min(0),
  })
  .refine(
    (p) =>
      [...p.member_ids, ...(p.captain_id == null ? [] : [p.captain_id])].every(
        (pk) => String(pk) in p.draft_mmr_by_user_id,
      ),
    { message: 'Every recorded captain and member needs a recorded rating.' },
  );
export type TeamStatePayload = z.infer<typeof TeamStatePayloadSchema>;

// backend/tournament/serializers/team_state.py hydrate_people
export const AvailablePersonSchema = z.object({
  pk: Id,
  available: z.literal(true),
  username: z.string().nullable(),
  nickname: z.string().nullable(),
  avatar: z.string().nullable(),
  discordId: z.string().nullable(),
  discordNickname: z.string().nullable(),
  avatarUrl: z.string().nullable(),
});
export const UnavailablePersonSchema = z.object({
  pk: Id,
  available: z.literal(false),
});
export const TeamStatePersonSchema = z.discriminatedUnion('available', [
  AvailablePersonSchema,
  UnavailablePersonSchema,
]);
export type TeamStatePerson = z.infer<typeof TeamStatePersonSchema>;
export const TeamStatePeopleSchema = z.record(
  z.string(),
  TeamStatePersonSchema,
);
export type TeamStatePeople = z.infer<typeof TeamStatePeopleSchema>;

export const TEAM_STATE_ORIGINS = [
  'creation',
  'rollout_baseline',
  'mutation',
  'capture_refresh',
] as const;

// backend/tournament/serializers/team_state.py state_envelope
export const TeamStateEnvelopeSchema = z.object({
  id: z.uuid(),
  team_identity_id: Id,
  revision: z.number().int().min(1),
  schema_version: z.literal(1),
  recorded_at: z.iso.datetime({ offset: true }),
  origin: z.enum(TEAM_STATE_ORIGINS),
  view_mode: z.literal('pinned'),
  payload: TeamStatePayloadSchema,
});
export type TeamStateEnvelope = z.infer<typeof TeamStateEnvelopeSchema>;

// GET /api/team-states/<uuid>/ (backend/tournament/views/team_state.py)
export const TeamStateSchema = TeamStateEnvelopeSchema.extend({
  people: TeamStatePeopleSchema,
});
export type TeamState = z.infer<typeof TeamStateSchema>;

export type PinnedTeamReference = {
  mode: 'pinned';
  stateId: string;
  state: TeamState;
};
export type TeamViewReference =
  | { mode: 'live'; teamId: number }
  | PinnedTeamReference;

export type TeamHistorySelection =
  | { mode: 'live' }
  | { mode: 'pinned'; checkpointId: string }
  | { mode: 'unavailable'; reason: 'unavailable_pre_capture' };

export function statePersonIds(payload: TeamStatePayload): number[] {
  const ids = new Set<number>([
    ...payload.member_ids,
    ...payload.dropin_ids,
    ...payload.left_ids,
  ]);
  if (payload.captain_id != null) ids.add(payload.captain_id);
  if (payload.deputy_captain_id != null) ids.add(payload.deputy_captain_id);
  return [...ids];
}

/** Attaches a shared people dictionary (history pages) to one state envelope. */
export function withPeople(
  envelope: TeamStateEnvelope,
  people: TeamStatePeople,
): TeamState {
  const own: TeamStatePeople = {};
  for (const pk of statePersonIds(envelope.payload)) {
    const person = people[String(pk)];
    if (person) own[String(pk)] = person;
  }
  return { ...envelope, people: own };
}

export function pinnedReference(state: TeamState): PinnedTeamReference {
  return { mode: 'pinned', stateId: state.id, state };
}
