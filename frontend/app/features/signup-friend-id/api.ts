import { z } from 'zod';
import api from '~/components/api/axios';
import {
  eventSignupSchema,
  type EventSignupType,
} from '~/components/events/schemas';

// backend/org/views_profiles.py _serialize_dota_profile (the Friend ID fields)
export const MyFriendIdResponseSchema = z.object({
  steam_account_id: z.number().nullable(),
  steam_account_verified: z.boolean(),
  steam_account_verified_at: z.string().nullable(),
  steam_account_exists_checked: z.boolean(),
});

export type MyFriendIdResponse = z.infer<typeof MyFriendIdResponseSchema>;

interface FriendIdBody {
  steam_account_id: string;
}

/** Staff fill a held signup's missing Friend ID. */
export async function setSignupFriendId(
  signupId: number,
  steamAccountId: string,
): Promise<EventSignupType> {
  const body: FriendIdBody = { steam_account_id: steamAccountId };
  const response = await api.post(
    `/events/signups/${signupId}/friend-id/`,
    body,
  );
  return eventSignupSchema.parse(response.data);
}

/** The signed-in member fills their own Friend ID for an org's signups. */
export async function setMyFriendId(
  orgId: number,
  steamAccountId: string,
): Promise<MyFriendIdResponse> {
  const body: FriendIdBody = { steam_account_id: steamAccountId };
  const response = await api.patch(
    `/organizations/${orgId}/my-dota-profile/update/`,
    body,
  );
  return MyFriendIdResponseSchema.parse(response.data);
}
