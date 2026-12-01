import { z } from 'zod';
import type { JobStatus } from '~/features/discord-server-management/api.generated';

export {
  JobAcceptedSchema,
  JobStatusSchema,
  TeamChannelsResponseSchema,
  type ChannelJobOutcome,
  type CreateTeamChannelsRequest,
  type JobAccepted,
  type JobStatus,
  type MoveOutcome,
  type MoveRequest,
  type TeamChannelCategory,
  type TeamChannelRecord,
  type TeamChannelsResponse,
  type TeamChannelTeam,
} from '~/features/discord-server-management/api.generated';

export type TeamChannelScopeKind = 'tournament' | 'event';
export type TeamChannelScope = { kind: TeamChannelScopeKind; id: number };
export type TeamChannelAction = JobStatus['kind'];

export const TERMINAL_JOB_STATES: readonly JobStatus['state'][] = [
  'done',
  'partial',
  'failed',
];

export function isTerminalJob(job: JobStatus | null | undefined): boolean {
  return !!job && TERMINAL_JOB_STATES.includes(job.state);
}

// backend/tournament/views/tournament.py TournamentView.viewer (channel flags only)
export const TournamentChannelAccessSchema = z.object({
  discord_management_enabled: z.boolean(),
  can_manage_discord_channels: z.boolean(),
});
export type TournamentChannelAccess = z.infer<
  typeof TournamentChannelAccessSchema
>;
