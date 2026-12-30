import { expect, type APIRequestContext } from '@playwright/test';
import { z } from 'zod';
import { API_URL } from './base-url';

export const DemoUserSchema = z.object({
  pk: z.number().int(),
  username: z.string(),
  nickname: z.string(),
});
export type DemoUser = z.infer<typeof DemoUserSchema>;

export const OrganizerDemoDataSchema = z.object({
  league_pk: z.number().int(),
  disabled_league_pk: z.number().int(),
  season_pk: z.null(),
  users: z.object({
    admin: DemoUserSchema,
    staff: DemoUserSchema,
    team1_captain: DemoUserSchema,
    team2_captain: DemoUserSchema,
    team3_captain: DemoUserSchema,
    team4_captain: DemoUserSchema,
  }),
});
export type OrganizerDemoData = z.infer<typeof OrganizerDemoDataSchema>;

export const CaptainsDemoDataSchema = z.object({
  league_pk: z.number().int(),
  disabled_league_pk: z.number().int(),
  season_pk: z.number().int(),
  registration_season_pk: z.number().int(),
  spring_team_pk: z.number().int(),
  match_pks: z.object({
    report: z.number().int(),
    reschedule: z.number().int(),
  }),
  reschedule_default_slot_at: z.string().datetime({ offset: true }),
  teams: z.object({ captainA: z.string(), captainB: z.string() }),
  users: z.object({
    admin: DemoUserSchema,
    staff: DemoUserSchema,
    captainA: DemoUserSchema,
    captainB: DemoUserSchema,
    free_player: DemoUserSchema,
    free_star: DemoUserSchema,
  }),
});
export type CaptainsDemoData = z.infer<typeof CaptainsDemoDataSchema>;

export type SeasonDemoScenario = 'demo_organizer' | 'demo_captains';

/** Rebuilds a demo scenario's starting state; season and match pks change on every reset. */
export async function resetSeasonDemo(
  request: APIRequestContext,
  scenario: 'demo_organizer',
): Promise<OrganizerDemoData>;
export async function resetSeasonDemo(
  request: APIRequestContext,
  scenario: 'demo_captains',
): Promise<CaptainsDemoData>;
export async function resetSeasonDemo(
  request: APIRequestContext,
  scenario: SeasonDemoScenario,
): Promise<OrganizerDemoData | CaptainsDemoData> {
  const response = await request.post(`${API_URL}/tests/seasons/reset/`, {
    data: { scenario },
  });
  expect(response.status()).toBe(200);
  const body: unknown = await response.json();
  return scenario === 'demo_organizer'
    ? OrganizerDemoDataSchema.parse(body)
    : CaptainsDemoDataSchema.parse(body);
}

const RegisterTeamsSchema = z.object({ team_pks: z.array(z.number().int()) });
export type RegisterTeamsResult = z.infer<typeof RegisterTeamsSchema>;

const ReportRoundOneSchema = z.object({
  confirm_pk: z.number().int(),
  dispute_pk: z.number().int(),
  matches: z.record(
    z.string(),
    z.object({ team_a: z.string(), team_b: z.string() }),
  ),
});
export type ReportRoundOneResult = z.infer<typeof ReportRoundOneSchema>;

const OkSchema = z.object({ ok: z.literal(true) });
export type DemoStepOk = z.infer<typeof OkSchema>;

const STEP_SCHEMAS = {
  'demo_organizer:register_teams': RegisterTeamsSchema,
  'demo_organizer:report_round_one': ReportRoundOneSchema,
  'demo_organizer:finish_regular': OkSchema,
  'demo_captains:confirm_report': OkSchema,
} as const;

/** Runs one off-camera season action through the real services. */
export async function seasonDemoStep(
  request: APIRequestContext,
  scenario: 'demo_organizer',
  step: 'register_teams',
): Promise<RegisterTeamsResult>;
export async function seasonDemoStep(
  request: APIRequestContext,
  scenario: 'demo_organizer',
  step: 'report_round_one',
): Promise<ReportRoundOneResult>;
export async function seasonDemoStep(
  request: APIRequestContext,
  scenario: 'demo_organizer',
  step: 'finish_regular',
): Promise<DemoStepOk>;
export async function seasonDemoStep(
  request: APIRequestContext,
  scenario: 'demo_captains',
  step: 'confirm_report',
): Promise<DemoStepOk>;
export async function seasonDemoStep(
  request: APIRequestContext,
  scenario: SeasonDemoScenario,
  step: string,
): Promise<RegisterTeamsResult | ReportRoundOneResult | DemoStepOk> {
  const key = `${scenario}:${step}` as keyof typeof STEP_SCHEMAS;
  const schema = STEP_SCHEMAS[key];
  if (!schema) throw new Error(`Unknown season demo step ${key}`);
  const response = await request.post(`${API_URL}/tests/seasons/demo-step/`, {
    data: { scenario, step },
  });
  expect(response.status()).toBe(200);
  return schema.parse(await response.json());
}
