import {
  JobStatusSchema,
  type JobStatus,
  type TeamChannelsResponse,
} from '../schemas';

export function job(state: JobStatus['state'] = 'done'): JobStatus {
  return JobStatusSchema.parse({
    job_id: 'b1c4b6a2-0d39-4d5e-9b0b-0c2c3f1c0a11',
    kind: 'create',
    state,
    progress: null,
    total: null,
    error: null,
    moves: [],
    channels: [],
  });
}

export function channels(): TeamChannelsResponse {
  return {
    scope_kind: 'tournament',
    scope_id: 7,
    enabled: true,
    can_manage: true,
    in_progress: true,
    category_id: null,
    lobby: null,
    categories: [],
    teams: [],
    records: [],
    job: null,
  };
}
