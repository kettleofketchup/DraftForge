import api from '~/components/api/axios';
import {
  ActiveRestrictionListSchema,
  MemberRestrictionsSchema,
  RestrictionRowSchema,
  type ActiveRestriction,
  type AddRestrictionBody,
  type MemberRestrictions,
  type RestrictionRow,
} from './schemas';

function memberBase(orgId: number, userId: number): string {
  return `/organizations/${orgId}/members/${userId}/rsvp-restrictions`;
}

export async function getOrgRestrictions(
  orgId: number,
): Promise<ActiveRestriction[]> {
  const response = await api.get(`/organizations/${orgId}/rsvp-restrictions/`);
  return ActiveRestrictionListSchema.parse(response.data);
}

export async function getMemberRestrictions(
  orgId: number,
  userId: number,
): Promise<MemberRestrictions> {
  const response = await api.get(`${memberBase(orgId, userId)}/`);
  return MemberRestrictionsSchema.parse(response.data);
}

export async function addMemberRestriction(
  orgId: number,
  userId: number,
  body: AddRestrictionBody,
): Promise<RestrictionRow> {
  const response = await api.post(`${memberBase(orgId, userId)}/`, body);
  return RestrictionRowSchema.parse(response.data);
}

export async function liftMemberRestriction(
  orgId: number,
  userId: number,
  restrictionId: number,
): Promise<RestrictionRow> {
  const response = await api.post(
    `${memberBase(orgId, userId)}/${restrictionId}/lift/`,
  );
  return RestrictionRowSchema.parse(response.data);
}
