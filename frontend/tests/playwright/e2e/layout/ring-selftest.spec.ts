import { expect, test } from '@playwright/test';

import { sweepRings, type RingClip } from '../../fixtures/layout';

/**
 * The ring-clip detector's own regression tests: a true positive and a correctly-clipped
 * negative per predicate, on static fixtures so nothing but the detector can change the result.
 */
test.describe.configure({ retries: 0 });

const RING = 'box-shadow:0 0 0 2px rgb(150 100 250)';
// No UA focus outline: each fixture isolates one predicate.
const BOX =
  'display:block;width:120px;height:32px;border:0;margin:0;padding:0;outline:none';

const byId = (rings: RingClip[], id: string): RingClip[] =>
  rings.filter((r) => r.elKey.split('|')[1] === id);

test.describe('ring-clip detector self-test (@cicd)', () => {
  test('flags a ring flush with a scroll container, ignores inset and inset-by-margin rings', async ({
    page,
  }) => {
    await page.setContent(`
      <div style="overflow:auto;height:120px;width:300px">
        <button data-testid="flush" style="${BOX};${RING}">flush</button>
        <button data-testid="inset" style="${BOX};box-shadow:inset 0 0 0 2px rgb(150 100 250);margin-top:8px">inset</button>
        <button data-testid="spaced" style="${BOX};${RING};margin:8px 4px">spaced</button>
      </div>`);
    const rings = await sweepRings(page, { exclude: '' });

    const flush = byId(rings, 'flush');
    expect(flush, JSON.stringify(rings)).toHaveLength(1);
    expect(flush[0].state).toBe('rest');
    expect(flush[0].sides).toMatch(/top:2\.0/);
    expect(flush[0].sides).toMatch(/left:2\.0/);
    expect(byId(rings, 'inset')).toEqual([]);
    expect(byId(rings, 'spaced')).toEqual([]);
  });

  test('a ring at the visible edge of a scrolled container is not a finding, one at its content edge is', async ({
    page,
  }) => {
    await page.setContent(`
      <div id="sc" style="overflow:auto;height:100px;width:300px">
        <div style="height:60px"></div>
        <button data-testid="middle" style="${BOX};${RING};margin:8px 4px">middle</button>
        <div style="height:300px"></div>
        <button data-testid="last" style="${BOX};${RING};margin-left:4px">last</button>
      </div>`);
    // Puts `middle` exactly on the visible bottom edge: the ring is cut only until you scroll.
    await page.evaluate(() => {
      const sc = document.getElementById('sc')!;
      const mid = document.querySelector('[data-testid=middle]')!;
      sc.scrollTop +=
        mid.getBoundingClientRect().bottom - sc.getBoundingClientRect().bottom;
    });
    const rest = (await sweepRings(page, { exclude: '' })).filter(
      (r) => r.state === 'rest',
    );
    expect(byId(rest, 'middle')).toEqual([]);

    await page.evaluate(() => {
      const sc = document.getElementById('sc')!;
      sc.scrollTop = sc.scrollHeight;
    });
    const atEnd = byId(
      (await sweepRings(page, { exclude: '' })).filter(
        (r) => r.state === 'rest',
      ),
      'last',
    );
    expect(atEnd).toHaveLength(1);
    expect(atEnd[0].sides).toMatch(/bottom:2\.0/);
  });

  test('a clip host around a scroller does not cut what scrolling reveals', async ({
    page,
  }) => {
    // A dialog body: a vertical scroller inside an overflow-hidden frame of the same size.
    await page.setContent(`
      <div style="overflow:hidden;height:100px;width:300px;display:flex;flex-direction:column">
        <div id="sc" style="overflow-y:auto;overflow-x:hidden;flex:1;min-height:0">
          <div style="height:60px"></div>
          <button data-testid="edge" style="${BOX};${RING};margin:8px 4px">edge</button>
          <div style="height:300px"></div>
        </div>
      </div>`);
    await page.evaluate(() => {
      const sc = document.getElementById('sc')!;
      const el = document.querySelector('[data-testid=edge]')!;
      sc.scrollTop +=
        el.getBoundingClientRect().bottom - sc.getBoundingClientRect().bottom;
    });
    const shape = await page.evaluate(() => {
      const sc = document.getElementById('sc')!;
      const el = document.querySelector('[data-testid=edge]')!;
      return (
        sc.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom
      );
    });
    expect(
      Math.abs(shape),
      'the button must sit on the visible edge',
    ).toBeLessThan(1);
    const rest = (await sweepRings(page, { exclude: '' })).filter(
      (r) => r.state === 'rest',
    );
    expect(byId(rest, 'edge'), JSON.stringify(rest)).toEqual([]);
  });

  test('an outer clip host does not judge the axis an inner scroller scrolls', async ({
    page,
  }) => {
    // `hidden` sits below the scroller's visible window, 1px above the outer host's bottom edge:
    // the scroller hides it at any scroll position, so the outer host cannot cut its ring.
    await page.setContent(`
      <div style="overflow:hidden;width:300px;height:200px;margin:20px">
        <div style="overflow:auto;height:100px;width:300px">
          <div style="height:167px"></div>
          <button data-testid="hidden" style="${BOX};${RING};margin-left:4px">hidden</button>
          <div style="height:20px"></div>
        </div>
      </div>`);
    const rings = await sweepRings(page, { exclude: '' });
    expect(byId(rings, 'hidden'), JSON.stringify(rings)).toEqual([]);
  });

  test('a fixed element escapes a non-transformed clip host; a transformed one clips it', async ({
    page,
  }) => {
    await page.setContent(`
      <div style="overflow:hidden;width:200px;height:100px;margin:40px">
        <button data-testid="fixed-free" style="${BOX};${RING};position:fixed;left:40px;top:40px">free</button>
      </div>
      <div style="overflow:hidden;width:200px;height:100px;margin:40px;transform:translateZ(0)">
        <button data-testid="fixed-held" style="${BOX};${RING};position:fixed;left:0;top:0">held</button>
      </div>`);
    const rings = await sweepRings(page, { exclude: '' });
    expect(byId(rings, 'fixed-free')).toEqual([]);
    expect(byId(rings, 'fixed-held'), JSON.stringify(rings)).toHaveLength(1);
  });

  test('flags a focus ring only when focused, and not a body-level clip', async ({
    page,
  }) => {
    await page.setContent(`
      <style>
        .f { ${BOX}; outline:none }
        .f:focus-visible { ${RING} }
        body { overflow:hidden; margin:0 }
      </style>
      <div style="overflow:hidden;width:300px;height:80px;margin:20px">
        <button class="f" data-testid="focus-flush">focus</button>
      </div>
      <button class="f" data-testid="body-flush">body</button>`);
    const rings = await sweepRings(page, { exclude: '' });
    const focus = byId(rings, 'focus-flush');
    expect(focus, JSON.stringify(rings)).toHaveLength(1);
    expect(focus[0].state).toBe('focus');
    expect(byId(rings, 'body-flush')).toEqual([]);
  });

  test('forces focus without focusing: a tab that activates on focus is measured, not activated', async ({
    page,
  }) => {
    await page.setContent(`
      <style>
        .f { ${BOX}; outline:none }
        .f:focus-visible { ${RING} }
      </style>
      <div style="overflow:hidden;width:300px;height:80px;margin:20px">
        <button class="f" role="tab" aria-selected="false" data-testid="tab"
          onfocus="document.body.dataset.activated = 'yes'">tab</button>
      </div>`);
    const rings = await sweepRings(page, { exclude: '' });
    expect(byId(rings, 'tab'), JSON.stringify(rings)).toHaveLength(1);
    expect(
      await page.evaluate(() => document.body.dataset.activated ?? 'no'),
    ).toBe('no');
    expect(
      await page.evaluate(() => document.querySelector('[data-ring-focus]')),
    ).toBeNull();
  });

  test('measures a cut below the fold of a scroller without scrolling it', async ({
    page,
  }) => {
    await page.setContent(`
      <div id="sc" style="overflow:auto;height:100px;width:300px">
        <div style="height:400px"></div>
        <button data-testid="deep" style="${BOX};${RING};margin-top:8px">deep</button>
        <div style="height:400px"></div>
      </div>`);
    const deep = byId(await sweepRings(page, { exclude: '' }), 'deep');
    expect(deep).toHaveLength(1);
    expect(deep[0].sides).toMatch(/left:2\.0/);
    expect(
      await page.evaluate(() => document.getElementById('sc')!.scrollTop),
    ).toBe(0);
  });

  test('flags hover growth from plain and nested :hover rules', async ({
    page,
  }) => {
    await page.setContent(`
      <style>
        .h { ${BOX} }
        .grow:hover { transform: scale(1.1) }
        .nested { &:hover { @media (hover: hover) { ${RING} } } }
        .quiet:hover { background: red }
      </style>
      <div style="overflow:hidden;width:300px;height:200px;margin:20px">
        <button class="h grow" data-testid="hover-scale">scale</button>
        <button class="h nested" data-testid="hover-nested" style="margin-top:4px">nested</button>
        <button class="h quiet" data-testid="hover-quiet" style="margin-top:4px">quiet</button>
      </div>`);
    const rings = await sweepRings(page, { exclude: '' });
    const scale = byId(rings, 'hover-scale');
    expect(scale, JSON.stringify(rings)).toHaveLength(1);
    expect(scale[0].state).toBe('hover');
    const nested = byId(rings, 'hover-nested');
    expect(nested).toHaveLength(1);
    expect(nested[0].sides).toMatch(/left:2\.0/);
    expect(byId(rings, 'hover-quiet')).toEqual([]);
  });

  test('a transform that positions an element is not growth', async ({
    page,
  }) => {
    // React Flow places nodes with translate; one panned half out of the canvas is not a cut ring.
    await page.setContent(`
      <style> .node:hover { ${RING} } </style>
      <div style="overflow:hidden;width:300px;height:200px;margin:20px;position:relative">
        <div class="node" data-testid="panned"
          style="${BOX};position:absolute;transform:translate(250px, 20px)">node</div>
      </div>`);
    expect(byId(await sweepRings(page, { exclude: '' }), 'panned')).toEqual([]);
  });
});
