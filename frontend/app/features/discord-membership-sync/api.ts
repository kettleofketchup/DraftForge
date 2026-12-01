import { ZodError } from 'zod';
import api from '~/components/api/axios';
import { getLogger } from '~/lib/logger';
import {
  MembershipSyncStatusSchema,
  type MembershipSyncPatch,
  type MembershipSyncReconcile,
  type MembershipSyncStatus,
} from './schemas';

const log = getLogger('DiscordMembershipSync');
const base = (orgId: number) =>
  `/organizations/${orgId}/discord-membership-sync/`;
function parseStatus(data: unknown): MembershipSyncStatus {
  try {
    return MembershipSyncStatusSchema.parse(data);
  } catch (error) {
    if (error instanceof ZodError)
      log.error('Invalid membership sync response', error.issues);
    throw error;
  }
}
export async function getMembershipSync(
  orgId: number,
): Promise<MembershipSyncStatus> {
  return parseStatus((await api.get(base(orgId))).data);
}
export async function patchMembershipSync(
  orgId: number,
  body: MembershipSyncPatch,
): Promise<MembershipSyncStatus> {
  return parseStatus((await api.patch(base(orgId), body)).data);
}
export async function reconcileMembershipSync(
  orgId: number,
  body: MembershipSyncReconcile,
): Promise<MembershipSyncStatus> {
  return parseStatus((await api.post(`${base(orgId)}reconcile/`, body)).data);
}
