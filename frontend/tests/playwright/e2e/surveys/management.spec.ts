import { TemplateResultSchema } from '../../../../app/features/surveys/api.generated';
import { expect, loginAsUser, test, visitAndWait } from '../../fixtures';
import {
  answerAndReview,
  openSurveySection,
  resetSurveyScenario,
  selectSurveyResultsEvent,
} from '../../fixtures/surveys';

test('@cicd admin publishes and selects a template through finalized attendee and staff results', async ({
  context,
  page,
}) => {
  test.setTimeout(60_000); // Three logins and four full page loads.
  const data = await resetSurveyScenario(context.request, 'management');
  await loginAsUser(context, data.users.admin);
  await visitAndWait(page, `/organizations/${data.org_id}`);
  await page.getByTestId('org-settings-button').click();
  await page.getByTestId('org-settings-tab-surveys').click();
  await page.getByTestId('survey-template-create').click();
  await page
    .getByTestId('survey-template-title')
    .fill('Synthetic future feedback');
  await page
    .getByTestId('survey-editor-question-0')
    .fill('What should improve?');
  await page.getByTestId('survey-template-enabled').click();
  const published = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/organizations/${data.org_id}/templates/`) &&
      r.request().method() === 'POST',
  );
  await page.getByTestId('org-settings-save').click();
  const publication = await published;
  expect(publication.ok()).toBeTruthy();
  const created = TemplateResultSchema.parse(await publication.json());
  await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0);

  await visitAndWait(page, `/events/${data.event_id}`);
  await expect(page.getByTestId('event-surveys')).toBeVisible();
  const clear = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/surveys/events/${data.event_id}/`) &&
      r.request().method() === 'PUT',
  );
  await page.getByTestId('survey-selection-clear').click();
  await page.getByTestId('survey-selection-save').click();
  expect((await clear).ok()).toBeTruthy();
  const selected = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/surveys/events/${data.event_id}/`) &&
      r.request().method() === 'PUT',
  );
  await page.getByTestId(`survey-select-${created.id}`).click();
  await page.getByTestId('survey-selection-save').click();
  expect((await selected).ok()).toBeTruthy();
  const open = await resetSurveyScenario(
    context.request,
    'management',
    'finalize',
  );
  expect(open.state).toBe('open');
  expect(open.template_id).toBe(created.id);
  expect(open.questionnaire.title).toBe('Synthetic future feedback');

  await loginAsUser(context, open.users.attendee);
  await visitAndWait(page, '/surveys');
  await page.getByTestId(`pending-survey-${open.invitations.attendee}`).click();
  await answerAndReview(page, open, 'Synthetic management path response');
  await page.getByTestId('survey-confirm').click();
  await expect(page.getByTestId('survey-receipt')).toBeVisible();

  await loginAsUser(context, open.users.staff);
  await visitAndWait(page, `/organizations/${open.org_id}?tab=surveys`);
  await selectSurveyResultsEvent(page);
  const workspace = await openSurveySection(
    page,
    'responses',
    'Synthetic future feedback',
  );
  await expect(workspace.getByTestId('survey-results')).toContainText(
    'Synthetic management path response',
  );
  await expect(
    workspace.getByTestId('survey-workspace-tab-delivery'),
  ).toHaveCount(0);
});
