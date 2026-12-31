import type { Page, Request } from '@playwright/test';
import { expect, test } from '../../fixtures';

const MAINTAINER_PK = 1001;

const PUBLIC_USER_FIELDS = [
  'avatar',
  'avatarUrl',
  'discordId',
  'discordNickname',
  'nickname',
  'pk',
  'positions',
  'steam_account_id',
  'username',
].sort();

function recordApiRequests(page: Page): Request[] {
  const requests: Request[] = [];
  page.on('request', (req) => {
    if (new URL(req.url()).pathname.startsWith('/api/')) requests.push(req);
  });
  return requests;
}

function avatarRefreshCalls(requests: Request[]): Request[] {
  return requests.filter(
    (r) => new URL(r.url()).pathname === '/api/avatars/refresh/',
  );
}

test.describe('Public user payloads (@cicd)', () => {
  test('about page fetches maintainers, not the roster', async ({ page }) => {
    const requests = recordApiRequests(page);
    const maintainers = page.waitForResponse(
      (res) => new URL(res.url()).pathname === '/api/users/maintainers/',
    );

    await page.goto('/about');
    const response = await maintainers;
    expect(response.status()).toBe(200);

    const rows = (await response.json()) as Record<string, unknown>[];
    expect(rows).toHaveLength(1);
    expect(rows[0].pk).toBe(MAINTAINER_PK);
    expect(Object.keys(rows[0]).sort()).toEqual(PUBLIC_USER_FIELDS);
    expect(rows[0]).not.toHaveProperty('is_staff');

    const heading = page.getByRole('heading', {
      name: 'KettleOfKetchup',
      level: 2,
    });
    const headerRow = page
      .locator('div')
      .filter({ has: heading })
      .filter({ has: page.locator('img') })
      .last();
    const avatar = headerRow.locator('img').first();
    await expect(avatar).toBeVisible();
    await expect(avatar).not.toHaveAttribute('alt', 'User avatar');

    await page.waitForLoadState('networkidle');
    const rosterCalls = requests.filter(
      (r) => new URL(r.url()).pathname === '/api/users/',
    );
    expect(rosterCalls).toHaveLength(0);
    expect(avatarRefreshCalls(requests)).toHaveLength(0);
  });

  test('users page makes no avatar refresh call', async ({ page }) => {
    const requests = recordApiRequests(page);
    const roster = page.waitForResponse(
      (res) =>
        new URL(res.url()).pathname === '/api/users/' &&
        res.request().method() === 'GET',
    );

    await page.goto('/users');
    expect((await roster).status()).toBe(200);

    await page.waitForLoadState('networkidle');
    expect(avatarRefreshCalls(requests)).toHaveLength(0);
  });
});
