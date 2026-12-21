import { expect, test, type Page } from '@playwright/test';

import { auditLayout, trackPageLoads } from '../../fixtures/layout';

/**
 * The audit measures a page after it has loaded. Each fixture swaps a placeholder for a spill
 * once loading ends, so a state measured too early misses the spill or is recorded unsettled.
 */
test.describe.configure({ retries: 0 });

const ORIGIN = 'https://layout-ready.test';
const VP = [{ width: 900, height: 800 }];

const SPILL =
  '<div style="border:1px solid rgb(120 120 120);width:160px;margin:8px;background:rgb(255 255 255)">' +
  '<div data-testid="late-spill" style="width:260px;background:rgb(220 225 250)">late</div></div>';

const fixturePage = (script: string, placeholder: string): string =>
  `<!doctype html><html><head><style>
  body{margin:0;font:14px sans-serif;background:rgb(255 255 255)}
</style></head><body>
<main id="main"><p>readiness fixture</p><div id="slot">${placeholder}</div></main>
<script>
  const show = () => { document.getElementById('slot').innerHTML = ${JSON.stringify(SPILL)}; };
  ${script}
</script></body></html>`;

/** A loading placeholder that does not declare itself busy, replaced when a slow fetch returns. */
const FETCH_PAGE = fixturePage(
  "fetch('/api/slow/').then(show);",
  '<p>loading</p>',
);

/** An aria-busy placeholder that outlasts the probe's settle cap. */
const BUSY_PAGE = fixturePage(
  'setTimeout(show, 2500);',
  '<div aria-busy="true" style="height:40px">loading</div>',
);

async function serve(p: Page, body: string): Promise<void> {
  await p.route(`${ORIGIN}/api/slow/`, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.fulfill({ contentType: 'application/json', body: '{}' });
  });
  await p.route(`${ORIGIN}/ready`, (route) =>
    route.fulfill({ contentType: 'text/html', body }),
  );
  trackPageLoads(p);
  await p.goto(`${ORIGIN}/ready`);
}

test.describe('audit readiness self-test (@cicd)', () => {
  test('waits for in-flight data before measuring', async ({ page: p }) => {
    await p.setViewportSize(VP[0]);
    await serve(p, FETCH_PAGE);
    const audit = await auditLayout(p, {
      label: 'selftest:ready-fetch',
      viewports: VP,
      routePattern: '/ready',
      known: [],
    });
    expect(
      audit.fresh.map((f) => `${f.kind} ${f.state} ${f.findingKey}`),
      audit.message,
    ).toContainEqual(expect.stringMatching(/^spill base .*late-spill/));
    expect(audit.blind, audit.message).toEqual([]);
  });

  test('waits out a busy placeholder that outlasts the settle cap', async ({
    page: p,
  }) => {
    await p.setViewportSize(VP[0]);
    await serve(p, BUSY_PAGE);
    const audit = await auditLayout(p, {
      label: 'selftest:ready-busy',
      viewports: VP,
      routePattern: '/ready',
      known: [],
    });
    expect(
      audit.fresh.map((f) => `${f.kind} ${f.state} ${f.findingKey}`),
      audit.message,
    ).toContainEqual(expect.stringMatching(/^spill base .*late-spill/));
    expect(audit.blind, audit.message).toEqual([]);
  });
});
