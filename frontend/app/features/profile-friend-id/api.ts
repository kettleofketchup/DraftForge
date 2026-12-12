import api from '~/components/api/axios';
import {
  ProfileUpdateResponseSchema,
  type ProfileFriendIdUpdate,
  type ProfileUpdateResponse,
} from './schemas';

export async function updateProfileFriendId(
  steamAccountId: number,
): Promise<ProfileUpdateResponse> {
  const body: ProfileFriendIdUpdate = { steam_account_id: steamAccountId };
  const response = await api.post('/profile_update', body);
  return ProfileUpdateResponseSchema.parse(response.data);
}
