import {
  checkBasicAccessibility,
  expect,
  test,
  visitAndWaitForHydration,
} from '../fixtures';

test.describe('Navigation and Basic Functionality', () => {
  test.beforeEach(async ({ page }) => {
    // Visit the home page and wait for React hydration before each test
    await visitAndWaitForHydration(page, '/');
  });

  test('@cicd does not link to the users page from the navbar', async ({
    page,
  }) => {
    await expect(page.locator('a[href="/users"]')).toHaveCount(0);
  });

  test('should be responsive and mobile-friendly', async ({ page }) => {
    // Test different viewport sizes
    const viewports = [
      { width: 375, height: 667, device: 'iPhone SE' },
      { width: 768, height: 1024, device: 'iPad' },
      { width: 1280, height: 720, device: 'Desktop' },
    ];

    for (const viewport of viewports) {
      await page.setViewportSize({
        width: viewport.width,
        height: viewport.height,
      });
      await visitAndWaitForHydration(page, '/');

      // Check that content is visible and accessible
      await expect(page.locator('body')).toBeVisible();

      // Ensure no horizontal scrolling on mobile
      if (viewport.width < 768) {
        const scrollWidth = await page.evaluate(
          () => document.body.scrollWidth,
        );
        expect(scrollWidth).toBeLessThanOrEqual(viewport.width + 1);
      }
    }
  });

  test('should load page assets correctly', async ({ page }) => {
    await visitAndWaitForHydration(page, '/');

    // Check that CSS is loaded (by verifying styled elements)
    const bodyMargin = await page.locator('body').evaluate((el) => {
      return window.getComputedStyle(el).margin;
    });
    expect(bodyMargin).not.toBe('');

    // Check for favicon
    const faviconResponse = await page.request.get('/favicon.ico');
    expect([200, 304]).toContain(faviconResponse.status());

    // Just verify the page loaded successfully
    await expect(page.locator('body')).toBeVisible();
  });

  test('should have accessibility basics', async ({ page }) => {
    await visitAndWaitForHydration(page, '/');

    // Use the flexible accessibility checker
    await checkBasicAccessibility(page);
  });

  test('should handle browser back/forward navigation', async ({ page }) => {
    // Navigate through several pages
    await visitAndWaitForHydration(page, '/');

    // Handle responsive navigation properly
    // Check if we're on mobile viewport (mobile menu button visible)
    const mobileMenuButton = page.locator(
      'button[aria-label="Open mobile menu"]',
    );
    const isMobileMenuVisible = await mobileMenuButton
      .isVisible()
      .catch(() => false);

    if (isMobileMenuVisible) {
      // Mobile navigation flow
      await mobileMenuButton.click();
      await page.waitForTimeout(300); // Wait for dropdown to open
      await page
        .locator('a')
        .filter({ hasText: /tournaments/i })
        .first()
        .click();
    } else {
      // Desktop navigation flow - use data-testid for reliable selection
      const navLink = page.locator('[data-testid="nav-link-tournaments"]');
      const isNavLinkVisible = await navLink.isVisible().catch(() => false);

      if (isNavLinkVisible) {
        await navLink.click();
      } else {
        // Fallback - try any tournaments link with force
        await page
          .locator('a')
          .filter({ hasText: /tournaments/i })
          .first()
          .click({ force: true });
      }
    }

    await expect(page).toHaveURL(/\/tournaments/);

    // Use browser back button
    await page.goBack();
    const baseUrl = page.url().split('/').slice(0, 3).join('/');
    expect(page.url()).toBe(`${baseUrl}/`);

    // Use browser forward button
    await page.goForward();
    await expect(page).toHaveURL(/\/tournaments/);
  });
});
