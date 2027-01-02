import { describe, expect, it } from 'vitest';

import {
  blend,
  contrast,
  formatRgb,
  oklabDistance,
  oklchToRgbClipped,
  oklchToRgbMapped,
  parseHex,
  quantize,
  rgbToHex,
  rgbToOklch,
} from '../color';

describe('hex', () => {
  it('round-trips', () => {
    expect(parseHex('#ff0080')).toEqual([1, 0, 128 / 255]);
    expect(rgbToHex(parseHex('#0b1f3a'))).toBe('#0b1f3a');
  });

  it.each(['', '#fff', '#12345', '#1234567', 'red', '#gggggg'])(
    'rejects %j',
    (value) => {
      expect(() => parseHex(value)).toThrow();
    },
  );

  it('clamps channels outside 0..1', () => {
    expect(rgbToHex([1.2, -0.1, 0.5])).toBe('#ff0080');
  });
});

describe('contrast', () => {
  it('is 21 for white on black, either way round', () => {
    expect(contrast(parseHex('#ffffff'), parseHex('#000000'))).toBeCloseTo(
      21,
      5,
    );
    expect(contrast(parseHex('#000000'), parseHex('#ffffff'))).toBeCloseTo(
      21,
      5,
    );
  });

  it('matches the WCAG value of a mid grey', () => {
    expect(contrast(parseHex('#777777'), parseHex('#ffffff'))).toBeCloseTo(
      4.48,
      2,
    );
  });
});

describe('oklch', () => {
  it('matches the browser on a near-black', () => {
    expect(rgbToHex(oklchToRgbClipped({ l: 0.145, c: 0, h: 0 }))).toBe(
      '#0a0a0a',
    );
  });

  it('clips each channel of an out-of-gamut colour', () => {
    // Chromium paints violet-500, oklch(0.606 0.25 292.717), as #8e51ff.
    expect(rgbToHex(oklchToRgbClipped({ l: 0.606, c: 0.25, h: 292.717 }))).toBe(
      '#8e51ff',
    );
  });

  it.each(['#db2777', '#0b1f3a', '#ffffff', '#000000', '#7c2d12'])(
    'keeps %s through a mapped round trip',
    (hex) => {
      expect(rgbToHex(oklchToRgbMapped(rgbToOklch(parseHex(hex))))).toBe(hex);
    },
  );

  it('gives greys hue 0', () => {
    expect(rgbToOklch(parseHex('#808080')).h).toBe(0);
  });

  it('mapping keeps lightness and hue where clipping would not', () => {
    const vivid = { l: 0.8, c: 0.3, h: 150 };
    const mapped = rgbToOklch(oklchToRgbMapped(vivid));
    expect(mapped.l).toBeCloseTo(0.8, 2);
    expect(Math.abs(mapped.h - 150)).toBeLessThan(1);
    expect(mapped.c).toBeLessThan(0.3);
    const clipped = rgbToOklch(oklchToRgbClipped(vivid));
    expect(Math.abs(clipped.h - 150)).toBeGreaterThan(1);
  });

  it('formats the painted colour', () => {
    expect(formatRgb(parseHex('#0b1f3a'))).toBe('rgb(11 31 58)');
    expect(formatRgb([1.2, -0.1, 0.5])).toBe('rgb(255 0 128)');
    expect(quantize([1.2, -0.1, 0.5])).toEqual([1, 0, 128 / 255]);
  });
});

it('blends source-over in gamma-encoded sRGB', () => {
  const white = parseHex('#ffffff');
  const black = parseHex('#000000');
  expect(blend(white, 0.5, black)).toEqual([0.5, 0.5, 0.5]);
  expect(blend(white, 0, black)).toEqual([0, 0, 0]);
});

it('measures OKLab distance', () => {
  const white = parseHex('#ffffff');
  expect(oklabDistance(white, white)).toBe(0);
  expect(oklabDistance(white, parseHex('#000000'))).toBeCloseTo(1, 3);
});
