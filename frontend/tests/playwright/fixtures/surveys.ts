import {
  expect,
  type APIRequestContext,
  type Locator,
  type Page,
} from '@playwright/test';
import { z } from 'zod';
import { QuestionnaireBodySchema } from '../../../app/features/surveys/api.generated';
import { API_URL } from './base-url';

export const SurveyScenarioSchema = z.enum([
  'responses',
  'management',
  'lifecycle',
  'permissions',
  'staff',
  'waiting',
  'conflict',
  'blocked',
  'accounts',
  'mobile',
  'layout',
]);
export type SurveyScenario = z.infer<typeof SurveyScenarioSchema>;
const roleIds = z.object({
  admin: z.number().int(),
  staff: z.number().int(),
  host: z.number().int(),
  helper: z.number().int(),
  attendee: z.number().int(),
  no_show: z.number().int(),
  outsider: z.number().int(),
});
const SurveyScenarioDataSchema = z.object({
  org_id: z.number().int(),
  org_name: z.string(),
  other_org_id: z.number().int(),
  event_id: z.number().int(),
  survey_id: z.string().uuid(),
  template_id: z.string().uuid(),
  revision_id: z.string().uuid(),
  question_id: z.string().uuid(),
  questionnaire: QuestionnaireBodySchema,
  users: roleIds,
  invitations: z.record(z.string(), z.string().uuid()),
  state: z.string(),
});
export type SurveyScenarioData = z.infer<typeof SurveyScenarioDataSchema>;

export async function resetSurveyScenario(
  request: APIRequestContext,
  scenario: SurveyScenario,
  action: 'reset' | 'finalize' | 'reopen' | 'prepare-resume' = 'reset',
): Promise<SurveyScenarioData> {
  const response = await request.post(`${API_URL}/tests/surveys/reset/`, {
    data: { scenario: SurveyScenarioSchema.parse(scenario), action },
  });
  expect(response.status()).toBe(200);
  return SurveyScenarioDataSchema.parse(await response.json());
}

export async function answerAndReview(
  page: Page,
  data: SurveyScenarioData,
  answer: string,
): Promise<void> {
  await expect(page.getByTestId('survey-confirm')).toHaveCount(0);
  await page.getByTestId(`survey-question-${data.question_id}`).fill(answer);
  await page.getByTestId('survey-review').click();
  await expect(page.getByTestId('survey-review-panel')).toContainText(answer);
}

export async function selectSurveyResultsEvent(page: Page): Promise<void> {
  const select = page.getByTestId('survey-results-event');
  await select.click();
  await select.press('Home');
  await select.press('Enter');
}

/** Opens a listed survey's workspace at `section`; `title` picks the survey. */
export async function openSurveySection(
  page: Page,
  section: 'overview' | 'responses' | 'delivery' | 'manage',
  title?: string,
): Promise<Locator> {
  const rows = page.getByTestId(/^survey-instance-[0-9a-f-]+$/);
  const row = title ? rows.filter({ hasText: title }) : rows.first();
  await row.getByTestId(/^survey-open-/).click();
  const workspace = page.getByTestId('survey-workspace');
  await expect(workspace).toBeVisible();
  if (section !== 'overview')
    await workspace.getByTestId(`survey-workspace-tab-${section}`).click();
  return workspace;
}
