import { z } from 'zod';
import type { ServerManagementConfig } from './api.generated';

export * from './api.generated';

export type ManagementState = ServerManagementConfig['state'];
export type SyncState = ServerManagementConfig['sync']['state'];
export type TeamChannelScopeKind = 'tournament' | 'event';
export type TeamChannelScope = { kind: TeamChannelScopeKind; id: number };
export type TeamChannelAction =
  | 'create'
  | 'remove'
  | 'move_to_teams'
  | 'move_to_lobby';

export const ACTIVE_SYNC_STATES: readonly SyncState[] = ['queued', 'running'];
export const TERMINAL_JOB_STATES = ['done', 'partial', 'failed'] as const;

// backend/tournament/serializers/tournament.py TournamentSerializer (ownership projection).
export const TournamentChannelContextSchema = z.object({
  organization_pk: z.number().nullable(),
});
export type TournamentChannelContext = z.infer<
  typeof TournamentChannelContextSchema
>;
