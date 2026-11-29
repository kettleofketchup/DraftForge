import { describe, expect, it } from 'vitest';
import type { ActiveDraftType } from '~/components/user';
import { isDraftOnScreen, offscreenDrafts } from '../utils';

const TEAM: ActiveDraftType = {
  type: 'team_draft',
  tournament_pk: 9,
  draft_state: 'in_progress',
};
const HERO: ActiveDraftType = {
  type: 'hero_draft',
  tournament_pk: 9,
  game_pk: 3,
  herodraft_pk: 12,
  draft_state: 'drafting',
};

describe('isDraftOnScreen', () => {
  it.each([
    '/tournament/9/teams/draft',
    '/tournament/9/teams/draft/',
    '/tournament/9/players/draft',
    '/tournament/9/bracket/draft',
  ])('team draft on %s', (path) => {
    expect(isDraftOnScreen(TEAM, path)).toBe(true);
  });

  it.each([
    '/tournament/10/teams/draft',
    '/tournament/9/teams',
    '/tournament/9/draft',
    '/tournament/9/teams/draft/5',
    '/tournament/9/teams/drafts',
    '/tournament/9/teams/draft-history',
    '/tournaments/9/teams/draft',
    '/user/draft',
    '/drafts',
    '/herodraft/9',
    '/x/tournament/9/teams/draft',
  ])('no team draft on %s', (path) => {
    expect(isDraftOnScreen(TEAM, path)).toBe(false);
  });

  it.each(['/herodraft/12', '/herodraft/12/'])('hero draft on %s', (path) => {
    expect(isDraftOnScreen(HERO, path)).toBe(true);
  });

  it.each([
    '/herodraft/13',
    '/herodraft/120',
    '/herodraft/12/extra',
    '/herodraft/abc',
    '/herodraft',
    '/x/herodraft/12',
    '/tournament/9/bracket/draft/12',
    '/tournament/9/teams/draft',
  ])('no hero draft on %s', (path) => {
    expect(isDraftOnScreen(HERO, path)).toBe(false);
  });
});

describe('offscreenDrafts', () => {
  it('drops only the draft on screen', () => {
    expect(offscreenDrafts([TEAM, HERO], '/herodraft/12')).toEqual([TEAM]);
    expect(offscreenDrafts([TEAM, HERO], '/tournament/9/teams/draft')).toEqual([
      HERO,
    ]);
    expect(offscreenDrafts([TEAM, HERO], '/events')).toEqual([TEAM, HERO]);
  });

  it('handles missing drafts', () => {
    expect(offscreenDrafts(undefined, '/')).toEqual([]);
  });
});
