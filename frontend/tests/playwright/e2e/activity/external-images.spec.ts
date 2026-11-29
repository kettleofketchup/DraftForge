/**
 * Inside the Activity, the SDK rewrites image src to /external/<prefix>/...,
 * which Discord's URL-mapping proxy serves. Those paths must never reach the
 * React Router SSR server.
 */

import type { Response } from '@playwright/test';
import {
  expect,
  openActivityHarness,
  setupDiscordActivity,
  test,
} from '../../fixtures';
import { BASE_URL } from '../../fixtures/base-url';
import { STUB_HEADER } from '../../fixtures/external-apis';

const isExternal = (r: Response) =>
  new URL(r.url()).pathname.startsWith('/external/');

test.describe('@cicd Discord Activity external images', () => {
  test('@cicd mapped avatar images load as images', async ({
    context,
    page,
  }) => {
    const external: Response[] = [];
    page.on('response', (r) => {
      if (isExternal(r)) external.push(r);
    });

    const setup = await setupDiscordActivity(context);
    const activity = await openActivityHarness(page, setup);
    await expect(activity.getByTestId('activity-header')).toBeVisible({
      timeout: 30_000,
    });
    await activity.getByTestId('activity-menu-trigger').click();
    await activity.getByTestId('activity-menu-bracket').click();
    await activity.getByTestId('activity-leave-confirm').click();
    await expect(
      activity
        .getByTestId('bracketContainer')
        .getByTestId('bracket-match-node'),
    ).toHaveCount(6);

    await expect
      .poll(() =>
        external.some((r) =>
          new URL(r.url()).pathname.startsWith('/external/avatars/api/'),
        ),
      )
      .toBe(true);
    for (const r of external) {
      expect.soft(r.status(), r.url()).toBe(200);
      expect.soft(r.headers()['content-type'], r.url()).toMatch(/^image\//);
      expect.soft(r.headers()[STUB_HEADER], r.url()).toBe('1');
    }
  });

  test('@cicd nginx answers /external/ itself, not the SSR server', async ({
    request,
  }) => {
    const resp = await request.get(
      `${BASE_URL}/external/avatars/api/?name=Example%20User`,
    );
    expect(resp.status()).toBe(404);
    expect(resp.headers()['content-type']).not.toContain('text/html');
  });
});
