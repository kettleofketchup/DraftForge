import { isAxiosError } from 'axios';
import { steamAccountIdConflictFromError } from '~/components/user/userCard/steamAccountIdConflict';

// Codes from backend events/eligibility/steam.py plus the staff 409 payload.
const FRIEND_ID_CODES: ReadonlySet<string> = new Set([
  'duplicate_friend_id',
  'steam_account_id_taken',
  'steam_account_not_found',
  'invalid_friend_id',
  'friend_id_already_set',
  'steam_lookup_rate_limited',
  'steam_account_verified_elsewhere',
]);

function nonEmpty(value: unknown): string | null {
  return typeof value === 'string' && value.length > 0 ? value : null;
}

/** Friend ID message from a failed save, for the form field; else null. */
export function friendIdErrorMessage(err: unknown): string | null {
  if (!isAxiosError(err) || !err.response) return null;
  const data: unknown = err.response.data;
  const known = steamAccountIdConflictFromError(data);
  if (known) return known;
  if (!data || typeof data !== 'object') return null;
  const { code, error, steam_account_id } = data as Record<string, unknown>;
  if (typeof code !== 'string' || !FRIEND_ID_CODES.has(code)) return null;
  return nonEmpty(error) ?? nonEmpty(steam_account_id);
}
