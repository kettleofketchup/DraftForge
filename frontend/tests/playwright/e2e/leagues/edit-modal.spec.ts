/**
 * League Page Edit Modal Tests
 *
 * Tests the edit modal functionality on league pages.
 * Verifies that admin users can edit leagues and form validation works.
 *
 * Edits a throwaway league so seeded leagues keep their names.
 *
 * Ported from Cypress: frontend/tests/cypress/e2e/10-leagues/02-edit-modal.cy.ts
 */

import type { Browser, BrowserContext } from '@playwright/test';

import {
  expect,
  getEventsTestData,
  LeaguePage,
  loginAdmin,
  postWithCsrf,
  test,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { getCsrfToken } from '../../fixtures/events';

let testLeagueId: number;

// "Zz" keeps it after the seeded leagues in the name-ordered list.
const LEAGUE_NAME = `Zz Edit Modal League ${Date.now()}`;
const EDITED_LEAGUE_NAME = `${LEAGUE_NAME} edited`;

const TEST_PRIZE_POOL = '$5,000';
const TEST_DESCRIPTION = 'Updated description from Playwright test';

async function withAdmin<T>(
  browser: Browser,
  fn: (context: BrowserContext) => Promise<T>,
): Promise<T> {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await loginAdmin(context);
    return await fn(context);
  } finally {
    await context.close();
  }
}

test.beforeAll(async ({ browser }) => {
  testLeagueId = await withAdmin(browser, async (context) => {
    const { orgPk } = await getEventsTestData(context);
    const resp = await postWithCsrf(context, `${API_URL}/leagues/`, {
      name: LEAGUE_NAME,
      organization: orgPk,
    });
    expect(resp.status(), await resp.text()).toBe(201);
    return (await resp.json()).pk;
  });
});

test.afterAll(async ({ browser }) => {
  if (!testLeagueId) return;
  await withAdmin(browser, async (context) => {
    const resp = await context.request.delete(
      `${API_URL}/leagues/${testLeagueId}/`,
      {
        headers: { 'X-CSRFToken': await getCsrfToken(context) },
      },
    );
    expect(resp.status(), `Delete league ${testLeagueId}`).toBe(204);
  });
});

test.describe('League Page - Edit Modal (e2e)', () => {
  test.beforeEach(async ({ loginAdmin }) => {
    await loginAdmin();
  });

  test('should show edit button for admin users', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.assertEditButtonVisible();
    await expect(leaguePage.editButton).toContainText('Edit League');
  });

  test('should open edit modal when clicking edit button', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.openEditModal();

    await expect(
      page.locator('[data-testid="edit-league-modal-heading"]'),
    ).toBeVisible();
    await expect(leaguePage.nameInput).toBeVisible();
    await expect(leaguePage.prizeInput).toBeVisible();
    await expect(leaguePage.descriptionInput).toBeVisible();
    await expect(leaguePage.rulesInput).toBeVisible();
    await expect(leaguePage.submitButton).toBeVisible();
  });

  test('should close modal when clicking cancel', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.openEditModal();

    await leaguePage.closeEditModal();

    await leaguePage.assertEditModalNotVisible();
  });

  test('should populate form with current league data', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.openEditModal();

    const nameValue = await leaguePage.nameInput.inputValue();
    expect(nameValue).not.toBe('');
  });

  test('should validate required fields', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.openEditModal();

    await leaguePage.nameInput.clear();

    await leaguePage.submitEditForm();

    await expect(
      page.locator('[data-testid="form-error-message"]'),
    ).toBeVisible({ timeout: 5000 });
  });

  test('should update league successfully', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.openEditModal();

    await leaguePage.fillEditForm({
      name: EDITED_LEAGUE_NAME,
      prizePool: TEST_PRIZE_POOL,
      description: TEST_DESCRIPTION,
    });

    await leaguePage.submitEditForm();

    await expect(
      page.locator('[data-sonner-toast][data-type="success"]'),
    ).toBeVisible({ timeout: 10000 });

    await leaguePage.assertEditModalNotVisible();

    // .first(): the name can also appear in the breadcrumb.
    await expect(page.getByText(EDITED_LEAGUE_NAME).first()).toBeVisible({
      timeout: 5000,
    });
  });

  test('should not show edit button for non-admin users', async ({
    page,
    loginUser,
  }) => {
    await loginUser();

    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');

    await leaguePage.assertEditButtonNotVisible();
  });
});

test.describe('League Page - Edit Modal Accessibility (e2e)', () => {
  test.beforeEach(async ({ page, loginAdmin }) => {
    await loginAdmin();
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'info');
    await leaguePage.openEditModal();
  });

  test('should have proper form labels', async ({ page }) => {
    const leaguePage = new LeaguePage(page);

    await leaguePage.assertFormLabelsVisible();
  });

  test('should close modal with Escape key', async ({ page }) => {
    const leaguePage = new LeaguePage(page);

    await leaguePage.closeEditModalWithEscape();

    await leaguePage.assertEditModalNotVisible();
  });
});
