/**
 * openDraftModal's socket-readiness budget.
 *
 * Tournament: 'draft_completed' (read only; the completed view still opens a draft socket).
 */

import {
  expect,
  fetchTimerTournament,
  loginAdmin,
  openDraftModal,
  test,
} from '../../fixtures';

const KEY = 'draft_completed';
const BUDGET_MS = 3_000;

test.describe('openDraftModal socket readiness (@cicd)', () => {
  let pk: number;

  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
    pk = (await fetchTimerTournament(context, KEY)).pk;
  });

  test('a page load slower than the budget does not consume it', async ({
    page,
  }) => {
    await page.route(`**/tournament/${pk}/teams`, async (route) => {
      if (route.request().resourceType() !== 'document') {
        return route.fallback();
      }
      await new Promise((r) => setTimeout(r, BUDGET_MS + 2_000));
      return route.fallback();
    });

    await openDraftModal(page, pk, { socketTimeoutMs: BUDGET_MS });
  });

  test('a draft socket that never opens fails', async ({ page }) => {
    await page.routeWebSocket('**/api/draft/**', () => undefined);

    await expect(
      openDraftModal(page, pk, { socketTimeoutMs: BUDGET_MS }),
    ).rejects.toThrow(
      `no draft socket opened within ${BUDGET_MS} ms of the draft modal rendering`,
    );
  });
});
