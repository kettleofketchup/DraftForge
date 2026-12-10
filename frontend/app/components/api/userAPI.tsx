/**
 * User API
 *
 * API functions for user, auth, profile, and search operations.
 */

import { isAxiosError } from 'axios';
import { z } from 'zod';
import type { SteamAccountIdHolder } from '~/components/user/userCard/steamAccountIdConflict';
import type { GuildMembers, UsersType, UserType } from '~/index';
import { getLogger } from '~/lib/logger';
import axios from './axios';

const log = getLogger('api');

// Auth
export async function fetchCurrentUser(): Promise<UserType> {
  const response = await axios.get<UserType>(`/current_user`);
  return response.data;
}

export async function logout(): Promise<void> {
  await axios.post(`/logout`);
}

// User CRUD
export async function fetchUsers(): Promise<UsersType> {
  await refreshAvatars();
  const response = await axios.get<UsersType>(`/users/`);
  return response.data;
}

export async function fetchUser(pk: number): Promise<UserType> {
  const response = await axios.get<UserType>(`/users/${pk}/`);
  return response.data as UserType;
}

export async function fetchUsersBulk(pks: number[]): Promise<UserType[]> {
  const response = await axios.post<UserType[]>(`/users/bulk/`, {
    pks,
  });
  return response.data;
}

export async function createUser(data: Partial<UserType>): Promise<UserType> {
  const response = await axios.post(`/user/register`, data);
  return response.data as UserType;
}

export async function updateUser(
  userId: number,
  data: Partial<UserType>,
): Promise<UserType> {
  const response = await axios.patch<UserType>(`/users/${userId}/`, data);
  return response.data;
}

/** Who already holds this Friend ID? `null` when it is free. */
export async function lookupSteamAccountIdHolder(
  steamAccountId: number,
): Promise<SteamAccountIdHolder | null> {
  const response = await axios.get<{ holder: SteamAccountIdHolder | null }>(
    `/users/steam-account-id/${steamAccountId}/`,
  );
  return response.data.holder;
}

export async function deleteUser(userId: number): Promise<void> {
  await axios.delete(`/users/${userId}/`);
}

// Profile
const ProfileUpdateResponseSchema = z
  .object({
    pk: z.number(),
    nickname: z.string().nullable().optional(),
    steam_account_id: z.number().nullable().optional(),
    steam_account_verified: z.boolean().optional(),
    steam_account_exists_checked: z.boolean().optional(),
    steam_account_not_found: z.boolean().optional(),
  })
  .passthrough();

export async function UpdateProfile(
  data: Partial<UserType>,
): Promise<UserType> {
  const response = await axios.post(`/profile_update`, data);
  return ProfileUpdateResponseSchema.parse(response.data) as UserType;
}

const PROFILE_FRIEND_ID_CODES: ReadonlySet<string> = new Set([
  'steam_account_not_found',
  'invalid_friend_id',
  'steam_lookup_rate_limited',
  'steam_unreachable_recheck',
  'steam_account_verified_elsewhere',
]);

/** Friend ID message from a failed UpdateProfile, for the form field; else null. */
export function profileFriendIdError(err: unknown): string | null {
  if (!isAxiosError(err) || !err.response) return null;
  const data: unknown = err.response.data;
  if (!data || typeof data !== 'object') return null;
  const { error, code } = data as { error?: unknown; code?: unknown };
  if (typeof error !== 'string' || error.length === 0) return null;
  if (err.response.status === 409) return error;
  if (typeof code === 'string' && PROFILE_FRIEND_ID_CODES.has(code)) {
    return error;
  }
  return null;
}

/**
 * Claim a user profile by merging the target user's data into the current user.
 * This links the current user's Steam account to the target profile.
 * @param targetUserId - The ID of the user profile to claim (must not have Steam ID)
 * @returns The updated current user with merged data
 */
export async function claimUserProfile(
  targetUserId: number,
): Promise<UserType> {
  const response = await axios.post<UserType>(`/users/${targetUserId}/claim/`);
  return response.data;
}

// Utility
export async function refreshAvatars(): Promise<void> {
  axios.post(`/avatars/refresh/`).catch((error: unknown) => {
    log.debug('Avatar refresh request failed', error);
  });
}

export interface SearchUserResult extends UserType {
  membership?: 'league' | 'org' | 'other_org' | null;
  membership_label?: string | null;
}

/** `scope: 'org_members'` returns only members of `orgId`, without membership annotations. */
export type UserSearchScope = 'org_members';

export async function searchUsers(
  query: string,
  orgId?: number,
  leagueId?: number,
  scope?: UserSearchScope,
): Promise<SearchUserResult[]> {
  const params: Record<string, string | number> = { q: query };
  if (orgId) params.org_id = orgId;
  if (leagueId) params.league_id = leagueId;
  if (scope) params.scope = scope;
  const response = await axios.get<SearchUserResult[]>('/users/search/', {
    params,
  });
  return response.data;
}

export async function get_dtx_members(): Promise<GuildMembers> {
  const response = await axios.get<GuildMembers>(`/discord/dtx_members`);
  if ('members' in response.data) {
    log.debug(response.data.members);
    return response.data.members as GuildMembers;
  } else {
    throw new Error("Key 'members' not found in response data");
  }
}
