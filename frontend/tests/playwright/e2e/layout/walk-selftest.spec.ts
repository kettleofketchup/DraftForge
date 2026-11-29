import { expect, test, type Page } from '@playwright/test';

import { auditLayout, type LayoutAudit } from '../../fixtures/layout';

/**
 * The state walk's own regression tests, on a static page served from a fake origin so
 * pushState works. Triggers behave like Radix: tabs select on mousedown only and their triggers
 * are rebuilt on every change, the menu opens on pointerdown only, and a dialog closes on
 * Escape. Each hidden state holds one spill, so a state the walk never reached stays green.
 */
test.describe.configure({ retries: 0 });

const ORIGIN = 'https://layout-walk.test';
const VP = [{ width: 900, height: 800 }];

const SPILL = (id: string): string =>
  `<div style="border:1px solid rgb(120 120 120);width:160px;margin:8px;background:rgb(255 255 255)">` +
  `<div data-testid="${id}" style="width:260px;background:rgb(220 225 250)">${id}</div></div>`;

const PAGE = `<!doctype html><html><head><style>
  body{margin:0;font:14px sans-serif;background:rgb(255 255 255)}
  [role=dialog],[role=menu]{position:fixed;top:40px;left:40px;background:rgb(245 245 245);border:1px solid rgb(0 0 0);padding:12px}
</style></head><body>
<main id="main">
  <p>walk fixture</p>
  <div role="tablist" data-testid="tabs-main" id="tabs-main"></div>
  <div id="panel"></div>
  <div role="tablist" data-testid="tabs-nav">
    <button role="tab" aria-selected="true" data-testid="home">home</button>
    <button role="tab" aria-selected="false" data-testid="away">away</button>
    <button role="tab" aria-selected="false" data-testid="later">later</button>
  </div>
  <button aria-expanded="false" aria-controls="more" data-testid="more-btn">more</button>
  <div id="more" hidden>${SPILL('collapse-spill')}</div>
  <button aria-haspopup="dialog" aria-expanded="false" data-testid="open-dialog">open dialog</button>
  <button aria-haspopup="menu" aria-expanded="false" data-testid="open-menu">open menu</button>
</main>
<script>
  const tabs = ['alpha', 'beta', 'delta'];
  let active = 'alpha';
  const panels = { alpha: '<p>alpha panel</p>', beta: ${JSON.stringify(SPILL('beta-spill'))}, delta: ${JSON.stringify(SPILL('delta-spill'))} };
  function render() {
    const tl = document.getElementById('tabs-main');
    tl.innerHTML = '';
    for (const t of tabs) {
      const b = document.createElement('button');
      b.setAttribute('role', 'tab');
      b.setAttribute('data-testid', 'tab-' + t);
      b.setAttribute('aria-selected', String(t === active));
      b.textContent = t;
      b.addEventListener('mousedown', () => { active = t; render(); });
      tl.appendChild(b);
    }
    document.getElementById('panel').innerHTML = panels[active];
  }
  render();
  document.querySelector('[data-testid=away]').addEventListener('mousedown', () => history.pushState({}, '', '/elsewhere'));
  const more = document.querySelector('[data-testid=more-btn]');
  more.addEventListener('click', () => {
    const open = more.getAttribute('aria-expanded') === 'true';
    more.setAttribute('aria-expanded', String(!open));
    document.getElementById('more').hidden = open;
  });
  window.__confirmed = false;
  const overlay = (role, html, trigger) => {
    const d = document.createElement('div');
    d.setAttribute('role', role);
    d.innerHTML = html;
    document.body.appendChild(d);
    trigger.setAttribute('aria-expanded', 'true');
    const close = (e) => {
      if (e.key !== 'Escape') return;
      d.remove();
      trigger.setAttribute('aria-expanded', 'false');
      document.removeEventListener('keydown', close);
    };
    document.addEventListener('keydown', close);
    return d;
  };
  const dlg = document.querySelector('[data-testid=open-dialog]');
  dlg.addEventListener('click', () => {
    const d = overlay('dialog', '<h2>dialog</h2>' + ${JSON.stringify(SPILL('dialog-spill'))} + '<button data-testid="confirm">Confirm</button>', dlg);
    d.querySelector('[data-testid=confirm]').addEventListener('click', () => { window.__confirmed = true; });
  });
  const menu = document.querySelector('[data-testid=open-menu]');
  menu.addEventListener('pointerdown', () => overlay('menu', '<div role="menuitem">item</div>' + ${JSON.stringify(SPILL('menu-spill'))}, menu));
</script></body></html>`;

async function serve(page: Page): Promise<void> {
  await page.route(`${ORIGIN}/**`, (route) =>
    route.fulfill({ contentType: 'text/html', body: PAGE }),
  );
  await page.goto(`${ORIGIN}/walk`);
}

const spillStates = (audit: LayoutAudit): Record<string, string> => {
  const out: Record<string, string> = {};
  for (const f of audit.fresh) {
    if (f.kind === 'spill') out[f.findingKey.split('|')[1]] = f.state;
  }
  return out;
};

/** Three row openers sharing a testid; opening one unmounts the rest, as a virtualized list does. */
const ROWS_PAGE = `<!doctype html><html><head><style>
  body{margin:0;font:14px sans-serif;background:rgb(255 255 255)}
  [role=dialog]{position:fixed;top:40px;left:40px;background:rgb(245 245 245);border:1px solid rgb(0 0 0);padding:12px}
</style></head><body>
<main id="rows"></main>
<script>
  const rows = document.getElementById('rows');
  function render(n) {
    rows.innerHTML = '';
    for (let i = 0; i < n; i++) {
      const b = document.createElement('button');
      b.setAttribute('aria-haspopup', 'dialog');
      b.setAttribute('aria-expanded', 'false');
      b.setAttribute('data-testid', 'row-edit');
      b.textContent = 'edit ' + i;
      b.addEventListener('click', () => {
        render(1);
        fetch('/api/steam/auto-assign/', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ preview: i === 0 }) });
        const d = document.createElement('div');
        d.setAttribute('role', 'dialog');
        d.innerHTML = '<h2>row dialog</h2><p>edit this row</p><button>Save</button>';
        document.body.appendChild(d);
        const close = (e) => {
          if (e.key !== 'Escape') return;
          d.remove();
          render(3);
          document.removeEventListener('keydown', close);
        };
        document.addEventListener('keydown', close);
      });
      rows.appendChild(b);
    }
  }
  render(3);
</script></body></html>`;

test.describe('state walk self-test (@cicd)', () => {
  test('reaches every tab, disclosure, dialog and menu state, and records a derail', async ({
    page,
  }) => {
    await page.setViewportSize(VP[0]);
    await serve(page);
    const audit = await auditLayout(page, {
      label: 'selftest:walk',
      viewports: VP,
      routePattern: '/walk',
      known: [],
    });
    const states = audit.walk.map((w) => `${w.state}=${w.outcome}`);
    const msg = `${states.join('\n')}\n${audit.message}`;

    // Re-found by identity after each rebuild: delta is walked after beta replaced every trigger.
    expect(spillStates(audit), msg).toEqual({
      'beta-spill': 'tab:tab-beta',
      'delta-spill': 'tab:tab-delta',
      'collapse-spill': 'collapse:more-btn',
      'dialog-spill': 'dialog:open-dialog',
      'menu-spill': 'menu:open-menu',
    });
    expect(states, msg).toContain('tab:away=derailed');
    expect(
      audit.fresh.some((f) => f.kind === 'derailed' && f.state === 'tab:away'),
      msg,
    ).toBe(true);
    expect(
      states.some((s) => s.startsWith('tab:later')),
      'the walk stops at a derailed tablist',
    ).toBe(false);

    expect(
      await page.evaluate(
        () => (window as unknown as { __confirmed: boolean }).__confirmed,
      ),
    ).toBe(false);
    // Every state restored: the original tab is active, nothing is open, the path is back.
    expect(new URL(page.url()).pathname).toBe('/walk');
    await expect(page.locator('[role=dialog],[role=menu]')).toHaveCount(0);
    await expect(page.getByTestId('tab-alpha')).toHaveAttribute(
      'aria-selected',
      'true',
    );
    await expect(page.getByTestId('more-btn')).toHaveAttribute(
      'aria-expanded',
      'false',
    );
  });

  test('a state over the budget is recorded as skipped, not dropped', async ({
    page,
  }) => {
    await page.setViewportSize(VP[0]);
    await serve(page);
    const audit = await auditLayout(page, {
      label: 'selftest:walk-budget',
      viewports: VP,
      routePattern: '/walk',
      budgetMs: 1,
      known: [],
    });
    const skipped = audit.walk.filter((w) => w.outcome === 'skipped');
    expect(skipped.length, JSON.stringify(audit.walk)).toBeGreaterThan(0);
    expect(audit.blind.join('\n')).toMatch(/skipped/);
  });

  test('the walk measures only inside root, and asserts the root exists', async ({
    page,
  }) => {
    await page.setViewportSize(VP[0]);
    await serve(page);
    await expect(
      auditLayout(page, {
        label: 'selftest:walk-root',
        root: '[data-testid=missing]',
        viewports: VP,
        known: [],
      }),
    ).rejects.toThrow(/root/);

    const audit = await auditLayout(page, {
      label: 'selftest:walk-root',
      root: '#panel',
      viewports: VP,
      states: ['scroll'],
      known: [],
    });
    expect(audit.fresh, audit.message).toEqual([]);
    expect(audit.walk.every((w) => w.outcome === 'measured')).toBe(true);
  });

  test('repeated row openers are walked once, and a preview POST is not a write', async ({
    page,
  }) => {
    await page.setViewportSize(VP[0]);
    await page.route(`${ORIGIN}/api/**`, (route) =>
      route.fulfill({ contentType: 'application/json', body: '{}' }),
    );
    await page.route(`${ORIGIN}/rows`, (route) =>
      route.fulfill({ contentType: 'text/html', body: ROWS_PAGE }),
    );
    await page.goto(`${ORIGIN}/rows`);
    const audit = await auditLayout(page, {
      label: 'selftest:walk-rows',
      viewports: VP,
      routePattern: '/rows',
      known: [],
    });
    const states = audit.walk.map((w) => `${w.state}=${w.outcome}`);
    const msg = `${states.join('\n')}\n${audit.message}`;
    expect(states, msg).toEqual(['base=measured', 'dialog:row-edit=measured']);
    expect(audit.writes, msg).toEqual([]);
    expect(audit.blind, msg).toEqual([]);
  });
});
