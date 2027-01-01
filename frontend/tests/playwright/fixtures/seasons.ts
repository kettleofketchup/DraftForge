import { expect, type APIRequestContext } from '@playwright/test';
import { z } from 'zod';
import { API_URL } from './base-url';

export const SeasonScenarioSchema = z.enum([
  'registration',
  'regular',
  'playoffs',
]);
export type SeasonScenario = z.infer<typeof SeasonScenarioSchema>;

const SeasonUserSchema = z.object({
  pk: z.number().int(),
  username: z.string(),
});

const SeasonScenarioDataSchema = z.object({
  league_pk: z.number().int(),
  disabled_league_pk: z.number().int(),
  season_pk: z.number().int(),
  users: z.record(z.string(), SeasonUserSchema),
});
export type SeasonScenarioData = z.infer<typeof SeasonScenarioDataSchema>;

/** Rebuilds one fixed-pk season scenario; season and team pks change on every reset. */
export async function resetSeasonScenario(
  request: APIRequestContext,
  scenario: SeasonScenario,
): Promise<SeasonScenarioData> {
  const response = await request.post(`${API_URL}/tests/seasons/reset/`, {
    data: { scenario: SeasonScenarioSchema.parse(scenario) },
  });
  expect(response.status()).toBe(200);
  return SeasonScenarioDataSchema.parse(await response.json());
}
