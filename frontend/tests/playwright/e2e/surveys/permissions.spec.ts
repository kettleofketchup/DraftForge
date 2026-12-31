import {
  expect,
  loginAsUser,
  postWithCsrf,
  test,
  visitAndWait,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { resetSurveyScenario } from '../../fixtures/surveys';

test('@cicd org staff cannot configure; host, helper and outsider cannot read results', async ({
  context,
}) => {
  const data = await resetSurveyScenario(context.request, 'permissions');
  await loginAsUser(context, data.users.staff);
  const configure = await postWithCsrf(
    context,
    `${API_URL}/surveys/organizations/${data.org_id}/templates/`,
    {},
  );
  expect(configure.status()).toBe(404);
  await loginAsUser(context, data.users.admin);
  const away = await context.request.get(
    `${API_URL}/surveys/organizations/${data.other_org_id}/templates/`,
  );
  expect(away.status()).toBe(404);
  for (const role of ['host', 'helper', 'outsider'] as const) {
    await loginAsUser(context, data.users[role]);
    const results = await context.request.get(
      `${API_URL}/surveys/${data.survey_id}/results/`,
    );
    expect(results.status()).toBe(404);
    const summary = await context.request.get(
      `${API_URL}/surveys/${data.survey_id}/summary/`,
    );
    expect(summary.status()).toBe(404);
  }
  await loginAsUser(context, data.users.no_show);
  expect(
    await (await context.request.get(`${API_URL}/surveys/me/`)).json(),
  ).toEqual([]);
});

test('@cicd switching accounts in the same browser hides private answers', async ({
  context,
  page,
}) => {
  const data = await resetSurveyScenario(context.request, 'accounts');
  await loginAsUser(context, data.users.attendee);
  await visitAndWait(page, `/surveys/${data.invitations.attendee}`);
  await page
    .getByTestId(`survey-question-${data.question_id}`)
    .fill('SYNTHETIC_ACCOUNT_PRIVATE');
  const save = page.waitForResponse(
    (r) => r.url().endsWith('/draft/') && r.request().method() === 'PUT',
  );
  await page.getByTestId('survey-save').click();
  expect((await save).status()).toBe(200);
  await context.clearCookies();
  await page.reload();
  await expect(page.getByTestId('survey-form')).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText(
    'SYNTHETIC_ACCOUNT_PRIVATE',
  );
  await loginAsUser(context, data.users.helper);
  await page.reload();
  await expect(page.getByTestId('survey-form')).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText(
    'SYNTHETIC_ACCOUNT_PRIVATE',
  );
  expect(
    (
      await context.request.get(
        `${API_URL}/surveys/invitations/${data.invitations.attendee}/`,
      )
    ).status(),
  ).toBe(404);
});
