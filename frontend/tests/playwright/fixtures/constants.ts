/**
 * Test Constants
 *
 * Shared constants for Playwright tests.
 */

export { API_URL, BASE_URL } from './base-url';

/** Mirrors backend/tests/populate/constants.py (populate_discord_name_sync_users). */
export const NAME_SYNC_USERNAME = 'name_sync_dragonclaw';
export const NAME_SYNC_GLOBAL_ONLY_USERNAME = 'name_sync_globalonly';

/** Mirrors backend/tests/populate/constants.py (populate_steam_verification_data). */
export const STEAM_VERIFY_EVENT_NAME = 'Steam Friend ID Verify Event';
export const STEAM_VERIFY_UNVERIFIED_USERNAME = 'steam_verify_unverified';
export const STEAM_VERIFY_UNVERIFIED_PK = 5101;
export const STEAM_VERIFY_UNVERIFIED_FRIEND_ID = 939924373;
export const STEAM_VERIFY_VERIFIED_USERNAME = 'steam_verify_verified';
export const STEAM_VERIFY_VERIFIED_PK = 5102;
export const STEAM_VERIFY_VERIFIED_FRIEND_ID = 939924374;

/** Mirrors backend/tests/populate/constants.py (populate_steam_friend_id_check_data). */
export const STEAM_FRIEND_ID_CHECK_EVENT_NAME = 'Steam Friend ID Check Event';
export const STEAM_FRIEND_ID_CHECK_UNCHECKED_PK = 5111;
export const STEAM_FRIEND_ID_CHECK_UNCHECKED_USERNAME =
  'steam_fid_check_unchecked';
export const STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID = 939924381;
export const STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID = 939924390;
export const STEAM_FRIEND_ID_CHECK_NO_ID_PK = 5112;
export const STEAM_FRIEND_ID_CHECK_NO_ID_USERNAME = 'steam_fid_check_no_id';
export const STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID = 939924391;
export const STEAM_FRIEND_ID_CHECK_FLAGGED_PK = 5113;
export const STEAM_FRIEND_ID_CHECK_FLAGGED_USERNAME = 'steam_fid_check_flagged';
export const STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID = 939924383;
export const STEAM_FRIEND_ID_CHECK_LEGACY_PK = 5114;
export const STEAM_FRIEND_ID_CHECK_LEGACY_USERNAME = 'steam_fid_check_legacy';
export const STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID = 939924384;
export const STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK = 5115;
export const STEAM_FRIEND_ID_CHECK_UNREACHABLE_USERNAME =
  'steam_fid_check_unreachable';
export const STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID = 939924385;
