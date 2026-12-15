import { isAxiosError } from 'axios';

const FRIEND_ID_ERROR_CODES: ReadonlySet<string> = new Set([
  'steam_account_not_found',
  'invalid_friend_id',
  'steam_lookup_rate_limited',
  'steam_unreachable_recheck',
  'steam_account_verified_elsewhere',
]);

/** Friend ID message from a failed profile update, for the form field; else null. */
export function profileFriendIdError(err: unknown): string | null {
  if (!isAxiosError(err) || !err.response) return null;
  const data: unknown = err.response.data;
  if (!data || typeof data !== 'object') return null;
  const { error, code } = data as { error?: unknown; code?: unknown };
  if (typeof error !== 'string' || error.length === 0) return null;
  if (err.response.status === 409) return error;
  if (typeof code === 'string' && FRIEND_ID_ERROR_CODES.has(code)) {
    return error;
  }
  return null;
}
