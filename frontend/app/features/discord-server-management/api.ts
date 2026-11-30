import { isAxiosError } from 'axios';
import api from '~/components/api/axios';
import {
  JobAcceptedSchema,
  JobStatusSchema,
  ServerManagementConfigSchema,
  ServerManagementErrorSchema,
  SyncQueuedSchema,
  TeamChannelsResponseSchema,
  TournamentChannelContextSchema,
  type AddCategoryRequest,
  type ConfirmRequired,
  type CreateTeamChannelsRequest,
  type IncludeChannelRequest,
  type JobAccepted,
  type JobStatus,
  type MoveRequest,
  type ServerManagementConfig,
  type ServerManagementError,
  type ServerManagementPatch,
  type SetRoleRequest,
  type SyncQueued,
  type TeamChannelScope,
  type TeamChannelsResponse,
  type TournamentChannelContext,
  type UpdateCategoryRequest,
} from './schemas';

/** A 409 `confirm_required`: repeat the request with `confirm: true` once the viewer agrees. */
export class ConfirmRequiredError extends Error {
  readonly body: ServerManagementError;
  readonly confirm: ConfirmRequired | null;
  readonly response: { status: number; data: ServerManagementError };

  constructor(body: ServerManagementError, status: number) {
    super(body.detail);
    this.name = 'ConfirmRequiredError';
    this.body = body;
    this.confirm = body.confirm;
    this.response = { status, data: body };
  }
}

/** The typed error body of a failed server-management call, or null when the body has no `code`. */
export function serverManagementErrorOf(
  err: unknown,
): ServerManagementError | null {
  if (err instanceof ConfirmRequiredError) return err.body;
  if (!isAxiosError(err)) return null;
  const data: unknown = err.response?.data;
  if (typeof data !== 'object' || data === null || !('code' in data))
    return null;
  return ServerManagementErrorSchema.parse(data);
}

async function write<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (err) {
    const body = serverManagementErrorOf(err);
    if (body?.code === 'confirm_required' && isAxiosError(err))
      throw new ConfirmRequiredError(body, err.response?.status ?? 409);
    throw err;
  }
}

const base = (orgId: number) =>
  `/discord/organizations/${orgId}/server-management`;

const scopeBase = ({ kind, id }: TeamChannelScope) =>
  `/discord/${kind === 'tournament' ? 'tournaments' : 'events'}/${id}/discord-channels`;

const EMPTY_PATCH: ServerManagementPatch = {
  enabled: null,
  admin_role_name: null,
  staff_role_name: null,
  admin_permissions: null,
  staff_permissions: null,
};

export async function getServerManagement(
  orgId: number,
): Promise<ServerManagementConfig> {
  const { data } = await api.get(`${base(orgId)}/`);
  return ServerManagementConfigSchema.parse(data);
}

export async function updateServerManagement(
  orgId: number,
  patch: Partial<ServerManagementPatch>,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.patch(`${base(orgId)}/`, {
      ...EMPTY_PATCH,
      ...patch,
    });
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function setDfRole(
  orgId: number,
  body: SetRoleRequest,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.post(`${base(orgId)}/roles/`, body);
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function addCategory(
  orgId: number,
  body: AddCategoryRequest,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.post(`${base(orgId)}/categories/`, body);
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function updateCategory(
  orgId: number,
  categoryPk: number,
  body: UpdateCategoryRequest,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.patch(
      `${base(orgId)}/categories/${categoryPk}/`,
      body,
    );
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function removeCategory(
  orgId: number,
  categoryPk: number,
  deleteChannel = false,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.delete(
      `${base(orgId)}/categories/${categoryPk}/`,
      deleteChannel ? { params: { delete_channel: 'true' } } : undefined,
    );
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function includeChannel(
  orgId: number,
  categoryPk: number,
  body: IncludeChannelRequest,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.post(
      `${base(orgId)}/categories/${categoryPk}/include/`,
      body,
    );
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function syncServerManagement(orgId: number): Promise<SyncQueued> {
  return write(async () => {
    const { data } = await api.post(`${base(orgId)}/sync/`);
    return SyncQueuedSchema.parse(data);
  });
}

export async function resetServerManagement(
  orgId: number,
): Promise<ServerManagementConfig> {
  return write(async () => {
    const { data } = await api.post(`${base(orgId)}/reset/`);
    return ServerManagementConfigSchema.parse(data);
  });
}

export async function getTeamChannels(
  scope: TeamChannelScope,
): Promise<TeamChannelsResponse> {
  const { data } = await api.get(`${scopeBase(scope)}/`);
  return TeamChannelsResponseSchema.parse(data);
}

export async function createTeamChannels(
  scope: TeamChannelScope,
  body: CreateTeamChannelsRequest,
): Promise<JobAccepted> {
  return write(async () => {
    const { data } = await api.post(`${scopeBase(scope)}/`, body);
    return JobAcceptedSchema.parse(data);
  });
}

export async function removeTeamChannels(
  scope: TeamChannelScope,
): Promise<JobAccepted> {
  return write(async () => {
    const { data } = await api.delete(`${scopeBase(scope)}/`);
    return JobAcceptedSchema.parse(data);
  });
}

export async function moveTeamMembers(
  scope: TeamChannelScope,
  body: MoveRequest,
): Promise<JobAccepted> {
  return write(async () => {
    const { data } = await api.post(`${scopeBase(scope)}/move/`, body);
    return JobAcceptedSchema.parse(data);
  });
}

export async function getDiscordJob(jobId: string): Promise<JobStatus> {
  const { data } = await api.get(`/discord/discord-jobs/${jobId}/`);
  return JobStatusSchema.parse(data);
}

export async function getTournamentChannelContext(
  tournamentId: number,
): Promise<TournamentChannelContext> {
  const { data } = await api.get(`/tournaments/${tournamentId}/`);
  return TournamentChannelContextSchema.parse(data);
}
