import type { Locator, Page } from '@playwright/test';

import {
  expect,
  getFirstLeague,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  formatReports,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';
import {
  getSignupHistoryData,
  type SignupHistoryData,
} from '../../fixtures/signup-history';

/**
 * The shared <Button> grows its surface (btn-surface ::after) on hover, never its layout box,
 * and only into the room its clip hosts leave: a full-width button flush with a dialog's scroll
 * viewport used to lose its sides to a hover scale. Two known cases are opened and swept for
 * hover findings, then really hovered: the box must not change, the surface must grow, and the
 * grown surface must stay inside every clip host.
 */
test.describe.configure({ retries: 0 });

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

const PLAYER_TRIGGER = '[role=button][aria-label^="View profile for"]';

const DISCORD_RESULTS = [1, 2, 3].map((n) => ({
  user: { id: `90000000000000001${n}`, username: `hover_member_${n}` },
  nick: `Hover Member ${n}`,
  has_site_account: false,
  site_user_pk: null,
}));

let orgPk: number;
let signup: SignupHistoryData;

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const league = await getFirstLeague(ctx);
  if (!league) throw new Error('No leagues. Run: just db::populate::fresh');
  const res = await ctx.request.get(`${API_URL}/leagues/${league.pk}/`);
  expect(res.ok()).toBe(true);
  const detail = (await res.json()) as {
    organization: number | { pk: number };
  };
  orgPk =
    typeof detail.organization === 'object'
      ? detail.organization.pk
      : detail.organization;
  signup = await getSignupHistoryData(ctx);
  await ctx.close();
});

/** The org reads as Discord-linked, so the add-user modal shows its Discord column. */
async function stubOrgDiscord(page: Page): Promise<void> {
  await page.route('**/api/organizations/*/', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      json: { ...body, discord_server_id: body.discord_server_id || '1' },
    });
  });
  await page.route('**/api/discord/search-discord-members/**', (route) =>
    route.fulfill({ json: { results: DISCORD_RESULTS } }),
  );
}

async function markDialog(page: Page): Promise<Locator> {
  const dialog = page.locator('[role=dialog]:visible').last();
  await expect(dialog).toBeVisible();
  await page.waitForLoadState('networkidle');
  await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));
  return dialog;
}

/** Resolves once the box has held still for several consecutive frames. */
async function waitForStillBox(button: Locator): Promise<void> {
  await button.evaluate(
    (el) =>
      new Promise<void>((resolve) => {
        let last = '';
        let still = 0;
        const tick = (): void => {
          const r = el.getBoundingClientRect();
          const box = `${r.x},${r.y},${r.width},${r.height}`;
          still = box === last ? still + 1 : 0;
          last = box;
          if (still >= 3) resolve();
          else requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      }),
  );
}

async function expectNoHoverGrowth(
  page: Page,
  vp: Vp,
  name: string,
  button: Locator,
): Promise<void> {
  await expect(button).toBeVisible();
  const rings = await sweepRings(page, {
    root: '[data-ring-root]',
    exclude: '',
  });
  const hover = rings.filter((r) => r.state === 'hover');
  expect(
    hover,
    `${name}\n${formatReports([ringOnlyReport(SIZES[vp], rings)])}`,
  ).toEqual([]);

  await waitForStillBox(button);
  const rest = await button.boundingBox();
  await button.hover();
  const hovered = await button.boundingBox();
  expect(rest, 'button has no box at rest').not.toBeNull();
  expect(hovered!.width, `${name}: hover widened the button`).toBeCloseTo(
    rest!.width,
    0,
  );
  expect(hovered!.height, `${name}: hover heightened the button`).toBeCloseTo(
    rest!.height,
    0,
  );

  const surface = await button.evaluate((el) => {
    const cs = getComputedStyle(el);
    const ps = getComputedStyle(el, '::after');
    const r = el.getBoundingClientRect();
    const out = (inset: string, border: string) =>
      -(parseFloat(inset) || 0) - (parseFloat(border) || 0);
    const grow = {
      t: out(ps.top, cs.borderTopWidth),
      r: out(ps.right, cs.borderRightWidth),
      b: out(ps.bottom, cs.borderBottomWidth),
      l: out(ps.left, cs.borderLeftWidth),
    };
    const painted = {
      top: r.top - grow.t,
      right: r.right + grow.r,
      bottom: r.bottom + grow.b,
      left: r.left - grow.l,
    };
    const cuts: string[] = [];
    for (
      let p = el.parentElement;
      p && p !== document.body;
      p = p.parentElement
    ) {
      const pcs = getComputedStyle(p);
      if (pcs.overflowX === 'visible' && pcs.overflowY === 'visible') continue;
      const pr = p.getBoundingClientRect();
      const L = pr.left + p.clientLeft;
      const T = pr.top + p.clientTop;
      const R = L + p.clientWidth;
      const B = T + p.clientHeight;
      if (pcs.overflowX !== 'visible') {
        if (painted.left < L - 0.25)
          cuts.push(`left:${(L - painted.left).toFixed(1)}`);
        if (painted.right > R + 0.25)
          cuts.push(`right:${(painted.right - R).toFixed(1)}`);
      }
      if (pcs.overflowY !== 'visible') {
        if (painted.top < T - 0.25)
          cuts.push(`top:${(T - painted.top).toFixed(1)}`);
        if (painted.bottom > B + 0.25)
          cuts.push(`bottom:${(painted.bottom - B).toFixed(1)}`);
      }
    }
    return { opacity: ps.opacity, grow, cuts, top: r.top, left: r.left };
  });
  expect(
    [surface.left, surface.top],
    `${name}: the button moved out from under the pointer after hover`,
  ).toEqual([hovered!.x, hovered!.y]);
  expect(surface.opacity, `${name}: hover surface not shown`).toBe('1');
  expect(
    Math.max(surface.grow.t, surface.grow.r, surface.grow.b, surface.grow.l),
    `${name}: hover surface did not grow ${JSON.stringify(surface.grow)}`,
  ).toBeGreaterThan(0.5);
  expect(surface.cuts, `${name}: hover surface cut by a clip host`).toEqual([]);
}

test.describe('button hover ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const vp of VIEWPORTS) {
    test(`player modal Dotabuff button at ${vp} keeps its box on hover`, async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(
        page,
        `/events/${signup.event_pk}/signups`,
      );
      await prepareLayoutProbe(page);
      const trigger = page.locator(`${PLAYER_TRIGGER}:visible`).first();
      await expect(trigger, 'no player trigger on the page').toBeVisible({
        timeout: 15_000,
      });
      // The modal grows as these land (full user swaps out "Loading...", the steam
      // detail adds the Steam/Verify row), moving the Dotabuff button under a held hover.
      const fullUser = /\/api\/users\/\d+\/$/;
      const steamDetail = /\/api\/users\/\d+\/steam-verification\/$/;
      const settled = Promise.all([
        page.waitForResponse((r) => fullUser.test(new URL(r.url()).pathname)),
        page.waitForResponse((r) =>
          steamDetail.test(new URL(r.url()).pathname),
        ),
      ]);
      await trigger.click();
      await settled;
      const dialog = await markDialog(page);
      await expect(dialog).toContainText('Player Profile');
      await expect(dialog.getByText('Loading...')).toHaveCount(0);
      await expectNoHoverGrowth(
        page,
        vp,
        'player-modal',
        dialog.getByRole('link', { name: 'Dotabuff' }),
      );
    });

    test(`add-user modal Refresh Discord Members at ${vp} keeps its box on hover`, async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await stubOrgDiscord(page);
      await visitAndWaitForHydration(page, `/organizations/${orgPk}?tab=users`);
      await page.locator('[data-testid="org-add-member-btn"]:visible').click();
      const modal = page.getByTestId('add-user-modal');
      await expect(modal).toBeVisible();
      await modal.getByTestId('add-user-search').fill('test');
      if (vp === '375x667')
        await modal.getByRole('tab', { name: 'Discord' }).click();
      await expect(modal.getByText('Hover Member 1')).toBeVisible({
        timeout: 10_000,
      });
      await prepareLayoutProbe(page);
      await markDialog(page);
      await expectNoHoverGrowth(
        page,
        vp,
        'add-user-discord',
        modal.getByRole('button', { name: 'Refresh Discord Members' }),
      );
    });
  }
});
