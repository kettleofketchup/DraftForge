import { z } from 'zod';

// backend/user/serializers.py UserSerializer (the Friend ID fields)
export const ProfileUpdateResponseSchema = z.object({
  pk: z.number(),
  steam_account_id: z.number().nullable(),
  steam_account_verified: z.boolean(),
  steam_account_verified_at: z.string().nullable(),
  steam_account_exists_checked: z.boolean(),
  steam_account_not_found: z.boolean(),
});

export type ProfileUpdateResponse = z.infer<typeof ProfileUpdateResponseSchema>;

export interface ProfileFriendIdUpdate {
  steam_account_id: number;
}
