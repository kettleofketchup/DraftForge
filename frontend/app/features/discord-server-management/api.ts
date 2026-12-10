import { isAxiosError } from 'axios';
import api from '~/components/api/axios';
import {
  ServerManagementConfigSchema,
  ServerManagementErrorSchema,
  SyncQueuedSchema,
  type AddCategoryRequest,
  type ConfirmRequired,
  type IncludeChannelRequest,
  type ServerManagementConfig,
  type ServerManagementError,
  type ServerManagementPatch,
  type SetRoleRequest,
  type SyncQueued,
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
