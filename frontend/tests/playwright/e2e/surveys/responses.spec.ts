import { expect, loginAsUser, test, visitAndWait } from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  answerAndReview,
  openSurveySection,
  resetSurveyScenario,
  selectSurveyResultsEvent,
} from '../../fixtures/surveys';

test('@cicd private draft, review, confirmation and unattributed staff results', async ({
  context,
  page,
}) => {
  test.setTimeout(60_000); // Three logins and five full page loads.
  const data = await resetSurveyScenario(context.request, 'responses');
  await loginAsUser(context, data.users.attendee);
  await visitAndWait(page, '/surveys');
  await page.getByTestId(`pending-survey-${data.invitations.attendee}`).click();
  const answer = 'Synthetic private event feedback';
  await page.getByTestId(`survey-question-${data.question_id}`).fill(answer);
  const saved = page.waitForResponse(
    (r) => r.url().endsWith('/draft/') && r.request().method() === 'PUT',
  );
  await page.getByTestId('survey-save').click();
  expect((await saved).status()).toBe(200);
  await page.reload();
  await expect(
    page.getByTestId(`survey-question-${data.question_id}`),
  ).toHaveValue(answer);
  await page.getByTestId('survey-review').click();
  await expect(page.getByTestId('survey-review-panel')).toContainText(answer);
  await expect(page.getByTestId('survey-privacy')).toContainText(
    'external delivery may be delayed or unavailable',
  );
  const empty = await context.request.get(
    `${API_URL}/surveys/${data.survey_id}/results/`,
  );
  expect(empty.status()).toBe(404);
  await page.getByTestId('survey-confirm').click();
  await expect(page.getByTestId('survey-receipt')).toBeVisible();
  await page.reload();
  await expect(page.getByTestId('survey-receipt')).toBeVisible();
  await loginAsUser(context, data.users.staff);
  const results = await context.request.get(
    `${API_URL}/surveys/${data.survey_id}/results/`,
  );
  expect(results.ok()).toBeTruthy();
  const wire = await results.text();
  expect(wire).toContain(answer);
  for (const forbidden of [
    'username',
    'discordId',
    'user_id',
    'invitation_id',
    'submitted_at',
  ])
    expect(wire).not.toContain(`"${forbidden}"`);
  await visitAndWait(page, `/organizations/${data.org_id}?tab=surveys`);
  await selectSurveyResultsEvent(page);
  await expect(page.getByTestId('survey-results-event')).toContainText(
    'Survey Fixture Event responses',
  );
  const staffView = await openSurveySection(page, 'responses');
  await expect(staffView.getByTestId('survey-results')).toContainText(answer);
  await expect(
    staffView.getByTestId('survey-workspace-tab-delivery'),
  ).toHaveCount(0);
  await loginAsUser(context, data.users.admin);
  await visitAndWait(page, `/organizations/${data.org_id}?tab=surveys`);
  await selectSurveyResultsEvent(page);
  const adminView = await openSurveySection(page, 'delivery');
  const summary = adminView.getByTestId('survey-delivery-summary');
  await expect(summary).toContainText('Held');
  await expect(summary).toContainText(
    'Survey export unavailable: durable receiver storage is not enabled.',
  );
  const deliveries = await context.request.get(
    `${API_URL}/surveys/${data.survey_id}/deliveries/`,
  );
  expect(deliveries.ok()).toBeTruthy();
  const body = await deliveries.json();
  expect(body.deliveries).toHaveLength(1);
  expect(body.deliveries[0].state).toBe('held');
});

test('@cicd mobile review does not overflow and keyboard confirms only after review', async ({
  context,
  page,
}) => {
  const data = await resetSurveyScenario(context.request, 'mobile');
  await page.setViewportSize({ width: 375, height: 812 });
  await loginAsUser(context, data.users.attendee);
  await visitAndWait(page, `/surveys/${data.invitations.attendee}`);
  await answerAndReview(page, data, 'A long synthetic answer '.repeat(15));
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await page.getByTestId('survey-confirm').focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('survey-receipt')).toBeVisible();
});
