import { describe, expect, it } from 'vitest';
import { GAME_TYPE } from '~/components/game/constants';
import {
  evaluateSignupGap,
  eventRequiresFriendId,
  hasStoredFriendId,
} from '../EventSignupModal/evaluateSignupGap';

const baseEvent = {
  id: 1,
  game_type: GAME_TYPE.DOTA2,
  require_steam_id: false,
  allow_active_mmr: true,
  allow_previous_rank: true,
  allow_battlecup_rating: true,
  discord_require_rank_screenshot: false,
  discord_require_battlecup_screenshot: false,
};

const completeProfile = {
  rank_status: 'active' as const,
  rank_medal: 'Legend 1',
  positions: {
    pos_1: true,
    pos_2: false,
    pos_3: false,
    pos_4: false,
    pos_5: false,
  },
  battle_cup_tier: null,
  rank_screenshot: null,
  battlecup_screenshot: null,
  mmr: null,
};

describe('evaluateSignupGap', () => {
  it('returns complete when nothing is missing', () => {
    expect(
      evaluateSignupGap(baseEvent as never, completeProfile as never),
    ).toBe('complete');
  });

  it('flags friend_id when required and missing (universal across game types)', () => {
    const event = { ...baseEvent, require_steam_id: true, game_type: 99 };
    expect(evaluateSignupGap(event as never, completeProfile as never)).toEqual(
      ['friend_id'],
    );
  });

  it('flags rank_status when missing on Dota 2', () => {
    const profile = { ...completeProfile, rank_status: '' };
    expect(evaluateSignupGap(baseEvent as never, profile as never)).toContain(
      'rank_status',
    );
  });

  it('flags rank_screenshot when required and missing for active rank', () => {
    const event = { ...baseEvent, discord_require_rank_screenshot: true };
    const profile = { ...completeProfile, rank_screenshot: null };
    expect(evaluateSignupGap(event as never, profile as never)).toContain(
      'rank_screenshot',
    );
  });

  it('does not flag rank_screenshot for previous rank', () => {
    const event = { ...baseEvent, discord_require_rank_screenshot: true };
    const profile = {
      ...completeProfile,
      rank_status: 'previous' as const,
      rank_screenshot: null,
    };
    expect(evaluateSignupGap(event as never, profile as never)).toBe(
      'complete',
    );
  });

  it('does not flag screenshots for never-rank when battlecup screenshot is present', () => {
    const event = { ...baseEvent, discord_require_battlecup_screenshot: true };
    const profile = {
      ...completeProfile,
      rank_status: 'never' as const,
      rank_medal: null,
      battle_cup_tier: 5,
      battlecup_screenshot: 'https://i.imgur.com/x.png',
    };
    expect(evaluateSignupGap(event as never, profile as never)).toBe(
      'complete',
    );
  });

  it('flags battle_cup_tier when never-rank without tier set', () => {
    const profile = {
      ...completeProfile,
      rank_status: 'never' as const,
      rank_medal: null,
      battle_cup_tier: null,
    };
    expect(evaluateSignupGap(baseEvent as never, profile as never)).toContain(
      'battle_cup_tier',
    );
  });

  it('returns multiple missing keys when profile is empty', () => {
    const event = { ...baseEvent, require_steam_id: true };
    const result = evaluateSignupGap(event as never, null);
    expect(result).not.toBe('complete');
    expect(result).toContain('friend_id');
    expect(result).toContain('rank_status');
    expect(result).toContain('positions');
  });

  it('no friend_id gap when the user has a steam_account_id', () => {
    const event = { ...baseEvent, require_steam_id: true };
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: 4294967295,
      }),
    ).toBe('complete');
  });

  it('still flags friend_id when the user has none', () => {
    const event = { ...baseEvent, require_steam_id: true };
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: null,
      }),
    ).toEqual(['friend_id']);
  });

  it('flags friend_id when the stored Friend ID was not found on Steam', () => {
    const event = { ...baseEvent, require_steam_id: true };
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: 123,
        steamAccountNotFound: true,
      }),
    ).toEqual(['friend_id']);
  });

  it('ignores a not-found flag when the event needs no Friend ID', () => {
    expect(
      evaluateSignupGap(baseEvent as never, completeProfile as never, {
        steamAccountId: 123,
        steamAccountNotFound: true,
      }),
    ).toBe('complete');
  });

  it('flags friend_id for require_profile_complete events', () => {
    const event = { ...baseEvent, require_profile_complete: true };
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: null,
      }),
    ).toEqual(['friend_id']);
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: 123,
      }),
    ).toBe('complete');
  });

  it('takes the backend Steam ID answer over the cached Friend ID', () => {
    const event = { ...baseEvent, require_steam_id: true };
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: null,
        hasRegisteredSteamId: true,
      }),
    ).toBe('complete');
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: 123,
        hasRegisteredSteamId: false,
      }),
    ).toEqual(['friend_id']);
  });

  it('still asks again when Steam could not find a registered ID', () => {
    const event = { ...baseEvent, require_steam_id: true };
    expect(
      evaluateSignupGap(event as never, completeProfile as never, {
        steamAccountId: 123,
        steamAccountNotFound: true,
        hasRegisteredSteamId: true,
      }),
    ).toEqual(['friend_id']);
  });
});

describe('hasStoredFriendId', () => {
  it('lets the member edit a cached ID the backend no longer has', () => {
    expect(hasStoredFriendId({ steamAccountId: 5 })).toBe(true);
    expect(
      hasStoredFriendId({ steamAccountId: 5, hasRegisteredSteamId: false }),
    ).toBe(false);
    expect(
      hasStoredFriendId({ steamAccountId: 5, steamAccountNotFound: true }),
    ).toBe(false);
  });
});

describe('eventRequiresFriendId', () => {
  it('prefers the backend effective Steam ID requirement', () => {
    const base = { require_steam_id: false, require_profile_complete: false };
    expect(eventRequiresFriendId(base)).toBe(false);
    expect(eventRequiresFriendId({ ...base, steam_id_required: true })).toBe(
      true,
    );
    expect(
      eventRequiresFriendId({ ...base, require_profile_complete: true }),
    ).toBe(true);
    expect(eventRequiresFriendId({ ...base, require_steam_id: true })).toBe(
      true,
    );
  });
});
