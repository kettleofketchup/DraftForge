import { z } from 'zod';
import {
  TeamStateEnvelopeSchema,
  TeamStatePeopleSchema,
} from '~/features/team-states/schemas';

const Id = z.number().int().positive();
const Timestamp = z.iso.datetime({ offset: true });

// backend/draft/models/history.py
export const HISTORY_AVAILABILITY = [
  'captured',
  'unavailable_pre_capture',
  'not_picked',
] as const;
export const HistoryAvailabilitySchema = z.enum(HISTORY_AVAILABILITY);
export type HistoryAvailability = z.infer<typeof HistoryAvailabilitySchema>;

export const CHECKPOINT_KINDS = [
  'initialized',
  'pick_committed',
  'pick_undone',
  'pick_skipped',
  'roster_rebuilt',
] as const;
export const CheckpointKindSchema = z.enum(CHECKPOINT_KINDS);
export type CheckpointKind = z.infer<typeof CheckpointKindSchema>;

export const DraftRunOriginSchema = z.enum(['new_run', 'resumed_at_rollout']);

// backend/tournament/serializers/draft.py draft_history_metadata
export const DraftHistoryMetaSchema = z.object({
  active_run_id: z.uuid().nullable(),
  latest_sequence: z.number().int().min(0).nullable(),
});
export type DraftHistoryMeta = z.infer<typeof DraftHistoryMetaSchema>;

// backend/draft/serializers/team_history.py run_envelope
export const DraftRunSchema = z.object({
  id: z.uuid(),
  origin: DraftRunOriginSchema,
  draft_style: z.string(),
  recorded_at: Timestamp,
  latest_sequence: z.number().int().min(1).nullable(),
  is_active: z.boolean(),
});
export type DraftRun = z.infer<typeof DraftRunSchema>;

// backend/draft/services/team_history.py _round_facts, plus history_availability from checkpoint_envelope
export const CheckpointRoundSchema = z.object({
  round_id: Id,
  pick_number: z.number().int().nullable(),
  pick_phase: z.number().int().nullable(),
  team_id: Id.nullable(),
  captain_id: Id.nullable(),
  choice_id: Id.nullable(),
  was_tie: z.boolean(),
  tie_roll_data: z.unknown().nullable(),
  history_availability: HistoryAvailabilitySchema,
});
export type CheckpointRound = z.infer<typeof CheckpointRoundSchema>;

// backend/draft/serializers/team_history.py checkpoint_envelope
export const DraftCheckpointSchema = z.object({
  id: z.uuid(),
  run_id: z.uuid(),
  sequence: z.number().int().min(1),
  kind: CheckpointKindSchema,
  recorded_at: Timestamp,
  round_id: Id.nullable(),
  pick_number: z.number().int().nullable(),
  pick_phase: z.number().int().nullable(),
  picker_id: Id.nullable(),
  drafting_team_id: Id.nullable(),
  choice_id: Id.nullable(),
  tie_facts: z.unknown().nullable(),
  draft_style: z.string(),
  team_states: z.record(z.string().regex(/^\d+$/), z.uuid().nullable()),
  rounds: z.array(CheckpointRoundSchema),
  previous_checkpoint_id: z.uuid().nullable(),
  superseded_checkpoint_id: z.uuid().nullable(),
  transition: z.record(z.string(), z.unknown()),
});
export type DraftCheckpoint = z.infer<typeof DraftCheckpointSchema>;

const StatesSchema = z.record(z.uuid(), TeamStateEnvelopeSchema);

// GET /api/draft/<id>/history/
export const DraftHistoryPageSchema = z.object({
  runs: z.array(DraftRunSchema),
  run_id: z.uuid(),
  checkpoints: z.array(DraftCheckpointSchema),
  states: StatesSchema,
  people: TeamStatePeopleSchema,
  next_cursor: z.number().int().min(1).nullable(),
});
export type DraftHistoryPage = z.infer<typeof DraftHistoryPageSchema>;

// GET /api/draft/<id>/checkpoints/<uuid>/
export const DraftCheckpointDetailSchema = z.object({
  checkpoint: DraftCheckpointSchema,
  states: StatesSchema,
  people: TeamStatePeopleSchema,
});
export type DraftCheckpointDetail = z.infer<typeof DraftCheckpointDetailSchema>;

// History fields added to live draft and round responses; other fields pass through untouched.
export const LiveRoundHistorySchema = z
  .object({
    committed_checkpoint_id: z.uuid().nullable().optional(),
    history_availability: HistoryAvailabilitySchema.optional(),
  })
  .loose();

export const LiveDraftHistorySchema = z
  .object({
    history: DraftHistoryMetaSchema.optional(),
    draft_rounds: z.array(LiveRoundHistorySchema).nullable().optional(),
  })
  .loose();
