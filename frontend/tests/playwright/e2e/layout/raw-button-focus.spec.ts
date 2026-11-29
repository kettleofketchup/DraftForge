import { expect, test, visitAndWaitForHydration } from '../../fixtures';
import { sweepRings } from '../../fixtures/layout';

/**
 * The app.css base styles for a <button> with no utilities of its own: keyboard focus shows an
 * outline a clipping ancestor cannot cut, and hover leaves the border alone.
 */
test.describe.configure({ retries: 0 });

const FIXTURE = `
  <div id="raw-button-fixture"
    style="position:fixed;top:120px;left:20px;z-index:9999;overflow:hidden;width:240px;height:80px">
    <input id="raw-button-before" aria-label="before" style="position:absolute;left:-9999px">
    <button type="button" id="raw-button" style="transition:none">Raw button</button>
  </div>`;

test.describe('raw button base styles (@cicd)', () => {
  test.beforeEach(async ({ page }) => {
    await visitAndWaitForHydration(page, '/');
    await page.evaluate((html) => {
      document.body.insertAdjacentHTML('beforeend', html);
    }, FIXTURE);
  });

  test('keyboard focus shows an outline the clip container does not cut', async ({
    page,
  }) => {
    const button = page.locator('#raw-button');
    await page.locator('#raw-button-before').focus();
    await page.keyboard.press('Tab');
    await expect(button).toBeFocused();

    const outline = await button.evaluate((el) => {
      const cs = getComputedStyle(el);
      return {
        focusVisible: el.matches(':focus-visible'),
        style: cs.outlineStyle,
        width: parseFloat(cs.outlineWidth),
        color: cs.outlineColor,
      };
    });
    expect(outline.focusVisible).toBe(true);
    expect(outline.style).not.toBe('none');
    expect(outline.width).toBeGreaterThanOrEqual(2);
    expect(outline.color).not.toMatch(/rgba\(0, 0, 0, 0\)|transparent/);

    await page.evaluate(() => (document.activeElement as HTMLElement).blur());
    const rings = await sweepRings(page, {
      root: '#raw-button-fixture',
      exclude: '',
    });
    expect(rings, JSON.stringify(rings)).toEqual([]);
  });

  test('hover does not paint the Vite starter border', async ({ page }) => {
    const button = page.locator('#raw-button');
    await button.hover();
    const border = await button.evaluate(
      (el) => getComputedStyle(el).borderTopColor,
    );
    expect(border).not.toBe('rgb(100, 108, 255)');
  });
});
