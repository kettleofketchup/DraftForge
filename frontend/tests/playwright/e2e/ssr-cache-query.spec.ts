import { expect, test } from '../fixtures';

// /events reads ?organization= during SSR: after filtered visits, plain
// /events must render and hydrate with the unfiltered "All" state.
test.describe.configure({ retries: 0 });

test.describe('/events after a filtered visit (@cicd)', () => {
  test('navigating to /events after a filtered visit hydrates cleanly', async ({
    page,
  }) => {
    const hydrationErrors: string[] = [];
    page.on('pageerror', (e) => {
      if (/hydrat/i.test(e.message)) hydrationErrors.push(e.message);
    });
    page.on('console', (m) => {
      if (m.type() === 'error' && /hydrat/i.test(m.text()))
        hydrationErrors.push(m.text());
    });

    await page.goto('/events?organization=7');
    await page.goto('/events?organization=7');
    const response = await page.goto('/events');
    expect(response?.status()).toBe(200);
    await expect(page.getByTestId('events-org-filter').first()).toContainText(
      'All',
    );
    expect(hydrationErrors).toEqual([]);
  });
});
