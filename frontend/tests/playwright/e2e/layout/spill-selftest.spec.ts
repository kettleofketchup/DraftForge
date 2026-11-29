import { expect, test } from '@playwright/test';

import {
  sweepLayoutOnce,
  sweepRingsAndSpills,
  type Spill,
} from '../../fixtures/layout';

/**
 * The spill rule's own regression tests: paint past the border box of the nearest ancestor that
 * draws an edge, with nothing clipping it. Static fixtures, so only the detector can change the
 * result; each positive has a shape guard and each negative a membership guard.
 */
test.describe.configure({ retries: 0 });

const CARD = 'border:1px solid rgb(120 120 120);width:200px;margin:24px';
const RING = 'box-shadow:0 0 0 2px rgb(200 50 50)';

const FIXTURES = `
  <style>body{margin:0;font:14px sans-serif;background:rgb(255 255 255)}</style>
  <div style="${CARD}" data-testid="card-ring">
    <div data-testid="ring-box" style="width:100%;padding:8px;${RING}">winner</div>
  </div>
  <div style="${CARD}" data-testid="card-wide">
    <div data-testid="wide-child" style="width:320px;background:rgb(220 225 250)">wide child</div>
  </div>
  <div style="${CARD}" data-testid="card-dedupe">
    <div data-testid="dedupe-outer" style="width:320px">outer text
      <p data-testid="dedupe-inner" style="width:310px;margin:0">inner text</p>
    </div>
  </div>
  <div style="${CARD};position:relative" data-testid="card-badge">
    <span data-testid="badge-hang" style="position:absolute;top:-8px;right:-8px;background:rgb(200 50 50);padding:2px">3</span>
    <span data-testid="badge-overhang" data-overhang style="position:absolute;top:-8px;left:-8px;background:rgb(200 50 50);padding:2px">4</span>
    <p style="margin:8px">badges</p>
  </div>
  <div style="${CARD}" data-testid="card-inset">
    <div data-testid="inset-box" style="padding:8px;box-shadow:inset 0 0 0 2px rgb(200 50 50)">inset winner</div>
  </div>
  <div style="${CARD}" data-testid="card-overhang">
    <div data-testid="overhang-box" data-overhang style="width:100%;padding:8px;${RING}">opted out</div>
  </div>
  <div style="${CARD}" data-testid="card-scroller">
    <div style="overflow:auto;height:40px">
      <div data-testid="scrolled-wide" style="width:400px;background:rgb(220 225 250)">wide inside a scroller</div>
      <div data-testid="scrolled-out" style="width:400px;margin-top:200px;background:rgb(220 225 250)">scrolled out</div>
    </div>
  </div>
  <div style="${CARD};overflow:hidden" data-testid="card-clip">
    <div data-testid="clipped-wide" style="width:320px;background:rgb(220 225 250)">clipped by its card</div>
  </div>
  <div style="${CARD}" data-testid="card-fixed">
    <div data-testid="fixed-wide" style="position:fixed;right:0;bottom:0;width:320px;background:rgb(220 225 250)">fixed</div>
    <p style="margin:8px">fixed host</p>
  </div>
  <div style="${CARD};padding:12px" data-testid="card-footer">
    <div style="border-top:1px solid rgb(120 120 120)">
      <div data-testid="footer-wide" style="width:210px;background:rgb(220 225 250)">past a top-only edge</div>
      <div data-testid="footer-spill" style="width:240px;background:rgb(220 225 250)">past the card</div>
    </div>
  </div>
  <style>.pseudo-badge{position:relative;margin:8px}.pseudo-badge::after{content:'9';position:absolute;top:-16px;right:-16px;background:rgb(200 50 50)}</style>
  <div style="${CARD}" data-testid="card-pseudo">
    <p class="pseudo-badge" data-testid="pseudo-badge">corner badge</p>
  </div>
    <style>[data-hotkey]{position:relative}[data-hotkey]::before{content:'K';position:absolute;top:-12px;left:-12px;background:rgb(0 0 0);color:rgb(255 255 255)}</style>
  <div style="${CARD}" data-testid="card-hotkey">
    <button data-testid="hotkey-btn" data-hotkey="k" style="margin:4px">hotkey</button>
  </div>`;

const byId = (spills: Spill[], id: string): Spill[] =>
  spills.filter((s) => s.elKey.split('|')[1] === id);

test.describe('spill detector self-test (@cicd)', () => {
  test('flags paint past a card edge and stays quiet on inset, opted-out, clipped and fixed paint', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1000, height: 1600 });
    await page.setContent(FIXTURES);

    const shape = await page.evaluate(() => {
      const r = (id: string) =>
        document.querySelector(`[data-testid=${id}]`)!.getBoundingClientRect();
      return {
        ringOver: r('ring-box').right - r('card-ring').right,
        wideOver: r('wide-child').right - r('card-wide').right,
        badgeOver: r('card-badge').top - r('badge-hang').top,
        scrolledOver: r('scrolled-wide').right - r('card-scroller').right,
      };
    });
    expect(
      shape.ringOver,
      'the ring box must overflow its card',
    ).toBeGreaterThan(2);
    expect(shape.wideOver).toBeGreaterThan(2);
    expect(shape.badgeOver).toBeGreaterThan(2);
    expect(
      shape.scrolledOver,
      'the scroller child must overflow geometrically',
    ).toBeGreaterThan(2);

    const report = await sweepLayoutOnce(page, { debugKeys: true });
    const spills = report.findings.flatMap((f) => f.spills);
    const msg = JSON.stringify(spills, null, 2);

    const ring = byId(spills, 'ring-box');
    expect(ring, msg).toHaveLength(1);
    expect(ring[0].container).toContain('card-ring');
    expect(ring[0].sides).toMatch(/right:1[6-9]/);
    expect(byId(spills, 'wide-child'), msg).toHaveLength(1);
    expect(byId(spills, 'badge-hang'), msg).toHaveLength(1);
    expect(byId(spills, 'badge-hang')[0].sides).toMatch(/top:/);
    expect(byId(spills, 'dedupe-outer'), msg).toHaveLength(1);
    expect(byId(spills, 'dedupe-inner'), 'nested spill is one defect').toEqual(
      [],
    );
    const pseudo = byId(spills, 'pseudo-badge');
    expect(pseudo, `an absolute ::after counts as paint\n${msg}`).toHaveLength(
      1,
    );
    expect(pseudo[0].sides).toMatch(/top:7\.0 right:7\.0/);
    const footer = byId(spills, 'footer-spill');
    expect(footer, msg).toHaveLength(1);
    expect(
      footer[0].container,
      'judged by the card, not the top-only footer',
    ).toContain('card-footer');

    for (const id of [
      'footer-wide',
      'inset-box',
      'overhang-box',
      'badge-overhang',
      'scrolled-wide',
      'scrolled-out',
      'clipped-wide',
      'fixed-wide',
      'hotkey-btn',
    ]) {
      expect(byId(spills, id), `${id}\n${msg}`).toEqual([]);
    }
    // Measured, not skipped: the negatives above are quiet because the rule cleared them.
    const measured = report.debugKeys!.spillCandidates;
    for (const id of [
      'inset-box',
      'scrolled-wide',
      'hotkey-btn',
      'wide-child',
    ]) {
      expect(
        measured.some((k) => k.split('|')[1] === id),
        `${id} must be in the spill population`,
      ).toBe(true);
    }
  });

  test('a spill that exists only at a narrow width is reported there', async ({
    page,
  }) => {
    await page.setContent(`
      <style>body{margin:0;font:14px sans-serif}</style>
      <div data-testid="col" style="border:1px solid rgb(120 120 120);width:50%;margin:0 auto">
        <div data-testid="winner" style="min-width:300px;padding:8px;${RING}">winner box</div>
      </div>`);
    await page.setViewportSize({ width: 1200, height: 600 });
    const wide = await sweepLayoutOnce(page, {});
    expect(
      byId(
        wide.findings.flatMap((f) => f.spills),
        'winner',
      ),
    ).toEqual([]);
    await page.setViewportSize({ width: 560, height: 600 });
    const narrow = await sweepLayoutOnce(page, {});
    expect(
      byId(
        narrow.findings.flatMap((f) => f.spills),
        'winner',
      ),
      JSON.stringify(narrow.findings),
    ).toHaveLength(1);
  });

  test('forced hover growth past a card is a spill; a focus ring over the edge is not', async ({
    page,
  }) => {
    await page.setContent(`
      <style>
        body{margin:0;font:14px sans-serif}
        .card{border:1px solid rgb(120 120 120);width:200px;margin:24px;padding:1px}
        .grow{display:block;width:100%;border:0;margin:0;padding:6px;outline:none}
        .grow:hover{transform:scale(1.1)}
        .ringed{display:block;width:100%;border:0;margin:0;padding:6px;outline:none}
        .ringed:focus-visible{box-shadow:0 0 0 3px rgb(80 80 250)}
      </style>
      <div class="card" data-testid="hover-card"><button class="grow" data-testid="grow">grows</button></div>
      <div class="card" data-testid="focus-card"><button class="ringed" data-testid="ringed">ringed</button></div>`);
    const { spills } = await sweepRingsAndSpills(page, {
      exclude: '',
      minSpillPx: 2,
    });
    const msg = JSON.stringify(spills, null, 2);
    const grow = spills.filter((s) => s.elKey.split('|')[1] === 'grow');
    expect(grow, msg).toHaveLength(1);
    expect(grow[0].state).toBe('hover');
    expect(
      spills.filter((s) => s.elKey.split('|')[1] === 'ringed'),
      msg,
    ).toEqual([]);
  });
});
