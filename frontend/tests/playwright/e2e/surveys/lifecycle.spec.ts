import {
  expect,
  loginAsUser,
  postWithCsrf,
  test,
  visitAndWait,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { answerAndReview, resetSurveyScenario } from '../../fixtures/surveys';

test('@cicd staff-only surveys open without Conduct and blocked DMs keep in-app fallback', async ({
  context,
  page,
}) => {
  const staff = await resetSurveyScenario(context.request, 'staff');
  await loginAsUser(context, staff.users.host);
  await visitAndWait(page, '/surveys');
  await expect(
    page.getByTestId(`pending-survey-${staff.invitations.host}`),
  ).toBeVisible();
  const blocked = await resetSurveyScenario(context.request, 'blocked');
  await loginAsUser(context, blocked.users.attendee);
  await visitAndWait(page, '/surveys');
  await page
    .getByTestId(`pending-survey-${blocked.invitations.attendee}`)
    .click();
  await answerAndReview(page, blocked, 'Blocked DM fallback answer');
  await page.getByTestId('survey-confirm').click();
  await expect(page.getByTestId('survey-receipt')).toBeVisible();
});

test('@cicd active edit conflict preserves original text rather than silently migrating it', async ({
  context,
  page,
  browser,
}) => {
  const data = await resetSurveyScenario(context.request, 'conflict');
  await loginAsUser(context, data.users.attendee);
  await visitAndWait(page, `/surveys/${data.invitations.attendee}`);
  await page
    .getByTestId(`survey-question-${data.question_id}`)
    .fill('Original unsaved private text');
  const admin = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await loginAsUser(admin, data.users.admin);
    const questionnaire = structuredClone(data.questionnaire);
    questionnaire.title = 'Updated survey fixture';
    const revision = await postWithCsrf(
      admin,
      `${API_URL}/surveys/${data.survey_id}/revision/`,
      {
        questionnaire,
        expected_revision: data.revision_id,
      },
    );
    expect(revision.status()).toBe(200);
  } finally {
    await admin.close();
  }
  const save = page.waitForResponse(
    (r) => r.url().endsWith('/draft/') && r.request().method() === 'PUT',
  );
  await page.getByTestId('survey-save').click();
  expect((await save).status()).toBe(409);
  await expect(page.getByTestId('survey-stale')).toContainText(
    'Original unsaved private text',
  );
  await page.getByTestId('survey-use-current').click();
  await expect(page.getByTestId('survey-recovered-answers')).toContainText(
    'Original unsaved private text',
  );
  await expect(
    page.getByTestId(`survey-question-${data.question_id}`),
  ).toHaveValue('');
});

test('@cicd completed attendee surveys wait for finalization and exclude no-shows', async ({
  context,
  page,
}) => {
  const waiting = await resetSurveyScenario(context.request, 'waiting');
  expect(waiting.state).toBe('waiting');
  expect(waiting.invitations).toEqual({});
  await loginAsUser(context, waiting.users.attendee);
  await visitAndWait(page, '/surveys');
  const pendingBefore = await context.request.get(`${API_URL}/surveys/me/`);
  expect(pendingBefore.ok()).toBeTruthy();
  expect(await pendingBefore.json()).toEqual([]);
  await expect(page.getByTestId('pending-surveys')).toHaveCount(0);
  const open = await resetSurveyScenario(
    context.request,
    'waiting',
    'finalize',
  );
  expect(open.state).toBe('open');
  expect(Object.keys(open.invitations).sort()).toEqual(['attendee', 'helper']);
  await page.reload();
  await expect(
    page.getByTestId(`pending-survey-${open.invitations.attendee}`),
  ).toBeVisible();
  await loginAsUser(context, open.users.no_show);
  const pending = await context.request.get(`${API_URL}/surveys/me/`);
  expect(pending.ok()).toBeTruthy();
  expect(await pending.json()).toEqual([]);
});

test('@cicd reopening pauses a saved draft and recompletion resumes without duplicate invitations', async ({
  context,
  page,
  browser,
}) => {
  const data = await resetSurveyScenario(context.request, 'lifecycle');
  await loginAsUser(context, data.users.attendee);
  await visitAndWait(page, `/surveys/${data.invitations.attendee}`);
  await page
    .getByTestId(`survey-question-${data.question_id}`)
    .fill('Synthetic resumable private draft');
  const saved = page.waitForResponse(
    (r) => r.url().endsWith('/draft/') && r.request().method() === 'PUT',
  );
  await page.getByTestId('survey-save').click();
  expect((await saved).status()).toBe(200);
  const admin = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await loginAsUser(admin, data.users.admin);
    const reopened = await resetSurveyScenario(
      admin.request,
      'lifecycle',
      'reopen',
    );
    expect(reopened.state).toBe('paused');
    const paused = await admin.request.get(
      `${API_URL}/surveys/events/${data.event_id}/`,
    );
    expect((await paused.json()).surveys[0].state).toBe('paused');
    await page.reload();
    await expect(page.getByTestId('survey-unavailable')).toContainText(
      'paused',
    );
    await expect(page.getByTestId('survey-save')).toHaveCount(0);
    await expect(page.getByTestId('survey-review')).toHaveCount(0);
    await expect(page.getByTestId('survey-confirm')).toHaveCount(0);
    await resetSurveyScenario(admin.request, 'lifecycle', 'prepare-resume');
    const completed = await postWithCsrf(
      admin,
      `${API_URL}/events/${data.event_id}/complete/`,
      {},
    );
    expect(completed.ok()).toBeTruthy();
    const resumed = await resetSurveyScenario(
      admin.request,
      'lifecycle',
      'finalize',
    );
    expect(resumed.survey_id).toBe(data.survey_id);
    expect(resumed.invitations).toEqual(data.invitations);
    expect(resumed.state).toBe('open');
  } finally {
    await admin.close();
  }
  await page.reload();
  await expect(
    page.getByTestId(`survey-question-${data.question_id}`),
  ).toHaveValue('Synthetic resumable private draft');
});
