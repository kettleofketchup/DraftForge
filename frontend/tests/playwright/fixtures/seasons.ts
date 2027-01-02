import { expect, type APIRequestContext } from '@playwright/test';
import { z } from 'zod';
import { API_URL } from './base-url';

export const SeasonScenarioSchema = z.enum([
  'registration',
  'regular',
  'playoffs',
  'templates',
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

const TemplatesScenarioDataSchema = SeasonScenarioDataSchema.extend({
  template_pk: z.number().int(),
  channel_id: z.string(),
});
export type TemplatesScenarioData = z.infer<typeof TemplatesScenarioDataSchema>;

/** Rebuilds one fixed-pk season scenario; season and team pks change on every reset. */
export async function resetSeasonScenario(
  request: APIRequestContext,
  scenario: 'templates',
): Promise<TemplatesScenarioData>;
export async function resetSeasonScenario(
  request: APIRequestContext,
  scenario: SeasonScenario,
): Promise<SeasonScenarioData>;
export async function resetSeasonScenario(
  request: APIRequestContext,
  scenario: SeasonScenario,
): Promise<SeasonScenarioData | TemplatesScenarioData> {
  const response = await request.post(`${API_URL}/tests/seasons/reset/`, {
    data: { scenario: SeasonScenarioSchema.parse(scenario) },
  });
  expect(response.status()).toBe(200);
  const body: unknown = await response.json();
  return scenario === 'templates'
    ? TemplatesScenarioDataSchema.parse(body)
    : SeasonScenarioDataSchema.parse(body);
}

const MatchRefSchema = z.object({
  pk: z.number().int(),
  round: z.number().int(),
  position: z.number().int(),
  team_a: z.object({ pk: z.number().int(), name: z.string() }).nullable(),
  team_b: z.object({ pk: z.number().int(), name: z.string() }).nullable(),
});
export type SeasonMatchRef = z.infer<typeof MatchRefSchema>;

/** A season's matches of one stage and round, by position (public read). */
export async function seasonRoundMatches(
  request: APIRequestContext,
  seasonPk: number,
  stage: 'regular' | 'playoff',
  round: number,
): Promise<SeasonMatchRef[]> {
  const response = await request.get(
    `${API_URL}/seasons/${seasonPk}/matches/`,
    { params: { stage, round } },
  );
  expect(response.status()).toBe(200);
  return z
    .array(MatchRefSchema.passthrough())
    .parse(await response.json())
    .sort((a, b) => a.position - b.position);
}
