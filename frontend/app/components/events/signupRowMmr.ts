import type { EventSignupType } from '~/components/events/schemas';
import { GAME_TYPE, type GameTypeValue } from '~/components/game/constants';
import type { DotaProfileData } from '~/components/user/UserEventStrip';
import type { UserType } from '~/components/user/types';
import { selectOrgMmr } from '~/store/selectOrgMmr';
import { isUserEntry, type UserEntry } from '~/store/userCacheTypes';

/** Org MMR for the event's game, then the API value, then self-reported (Dota only). */
export function signupRowMmr(
  user: UserEntry | UserType | undefined,
  signup: Pick<EventSignupType, 'org_user_mmr' | 'dota_profile'>,
  orgId: number | undefined,
  gameType: GameTypeValue,
): number | null {
  const cached =
    user && isUserEntry(user) ? selectOrgMmr(user, orgId, gameType) : undefined;
  if (cached != null) return cached;
  if (signup.org_user_mmr != null) return signup.org_user_mmr;
  if (gameType === GAME_TYPE.DOTA2) return signup.dota_profile?.mmr ?? null;
  return null;
}

const NO_POSITIONS: DotaProfileData['positions'] = {
  pos_1: false,
  pos_2: false,
  pos_3: false,
  pos_4: false,
  pos_5: false,
};

/** The signup's Dota profile with the row MMR, for rank and MMR badges. */
export function signupStripProfile(
  signup: EventSignupType,
  user: UserEntry | UserType | undefined,
  orgId: number | undefined,
  gameType: GameTypeValue,
): DotaProfileData | null {
  const baseProfile = signup.dota_profile as DotaProfileData | null;
  const orgMmr = signupRowMmr(user, signup, orgId, gameType);
  if (baseProfile) return { ...baseProfile, mmr: orgMmr };
  if (orgMmr == null) return null;
  return {
    positions: NO_POSITIONS,
    rank_status: 'never',
    rank_medal: null,
    mmr: orgMmr,
    rank_screenshot: null,
    battlecup_screenshot: null,
    battle_cup_tier: null,
  };
}
