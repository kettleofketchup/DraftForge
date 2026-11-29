import { describe, expect, it } from 'vitest';

import {
  type AnchorRect,
  placeHoverCard,
  VIEWPORT_MARGIN,
} from '../shared-popover-placement';

const anchor = (
  left: number,
  top = 100,
  width = 40,
  height = 20,
): AnchorRect => ({
  left,
  top,
  width,
  bottom: top + height,
});

const PHONE = { width: 375, height: 667 };
const DESKTOP = { width: 1440, height: 900 };

describe('placeHoverCard', () => {
  it('centres a 400px card under the anchor on desktop', () => {
    expect(placeHoverCard(anchor(700), 400, 126, DESKTOP)).toEqual({
      top: 124,
      left: 520,
      width: 400,
    });
  });

  it('caps the width to the phone viewport and keeps it on-screen', () => {
    for (const preferred of [400, 640]) {
      for (const left of [0, 160, 335]) {
        const p = placeHoverCard(anchor(left), preferred, 126, PHONE);
        expect(p.width).toBe(PHONE.width - 2 * VIEWPORT_MARGIN);
        expect(p.left).toBe(VIEWPORT_MARGIN);
        expect(p.left + p.width).toBeLessThanOrEqual(
          PHONE.width - VIEWPORT_MARGIN,
        );
      }
    }
  });

  it('clamps to the left and right edges when the card fits', () => {
    expect(placeHoverCard(anchor(0), 400, 126, DESKTOP).left).toBe(8);
    expect(placeHoverCard(anchor(1420), 400, 126, DESKTOP).left).toBe(1032);
  });

  it('flips above the anchor when it would overflow the bottom', () => {
    expect(placeHoverCard(anchor(700, 800), 400, 126, DESKTOP).top).toBe(670);
  });

  it('never places the card above the top margin', () => {
    expect(placeHoverCard(anchor(160, 500), 400, 700, PHONE).top).toBe(8);
  });

  it('never returns a negative width', () => {
    expect(
      placeHoverCard(anchor(0), 400, 126, { width: 10, height: 10 }).width,
    ).toBe(0);
  });
});
