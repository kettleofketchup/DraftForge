import { describe, expect, it, vi } from 'vitest';

vi.mock('../playwright/fixtures/base-url', () => ({
  BASE_URL: 'https://example.invalid',
  API_URL: 'https://example.invalid/api',
}));

import { SurveyScenarioSchema } from '../playwright/fixtures/surveys';
import {
  discoverAuditRoutes,
  resolveRoutePath,
  ROUTE_PARAM_OVERRIDES,
  unresolvedParams,
  type AuditSeed,
} from '../playwright/helpers/audit-routes';

const seed: AuditSeed = {
  eventPk: 1,
  orgPk: 2,
  leaguePk: 3,
  tournamentPk: 4,
  repeaterId: 5,
  heroDraftPk: 6,
  seasonId: 7,
  seasonLeaguePk: 8,
};

const invitationId = '00000000-0000-4000-8000-000000000001';

describe('private survey layout route', () => {
  it('accepts a dedicated layout scenario rather than reusing the mobile fixture', () => {
    expect(SurveyScenarioSchema.safeParse('layout').success).toBe(true);
  });

  it('is included with a resolver instead of excluded from the audit', () => {
    expect(discoverAuditRoutes()).toContain('/surveys/:invitationId');
    expect(unresolvedParams('/surveys/:invitationId')).toEqual([]);
  });

  it('uses an invitation resolved in the respondent context', () => {
    expect(
      resolveRoutePath('/surveys/:invitationId', { ...seed, invitationId }),
    ).toBe(`/surveys/${invitationId}`);
  });

  it('refuses to audit an invitation without its private fixture', () => {
    expect(() => resolveRoutePath('/surveys/:invitationId', seed)).toThrow(
      'Survey layout audit requires a respondent invitation',
    );
  });
});

describe('season route', () => {
  const pattern = '/leagues/:leagueId/seasons/:seasonId/:tab?';

  it('is discovered and fully resolvable', () => {
    expect(discoverAuditRoutes()).toContain(pattern);
    expect(unresolvedParams(pattern)).toEqual([]);
  });

  it('pairs the season with its own league through the override map', () => {
    expect(Object.keys(ROUTE_PARAM_OVERRIDES)).toContain(pattern);
    expect(resolveRoutePath(pattern, seed)).toBe('/leagues/8/seasons/7');
  });

  it('leaves other league routes on the default league', () => {
    expect(resolveRoutePath('/leagues/:leagueId/:tab?', seed)).toBe(
      '/leagues/3',
    );
  });
});
