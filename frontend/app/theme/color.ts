/** Gamma-encoded sRGB, 0..1 per channel. */
export type Rgb = readonly [r: number, g: number, b: number];
export type Oklch = { l: number; c: number; h: number };

type Triple = readonly [number, number, number];

const ACHROMATIC = 1e-4;
const GAMUT_EPSILON = 1e-4;

const clamp01 = (n: number) => Math.min(1, Math.max(0, n));

const toLinear = (v: number) =>
  v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
const toGamma = (v: number) =>
  v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055;

export function parseHex(hex: string): Rgb {
  if (!/^#[0-9a-f]{6}$/i.test(hex)) throw new Error(`not a #rrggbb: ${hex}`);
  const channel = (at: number) => parseInt(hex.slice(at, at + 2), 16) / 255;
  return [channel(1), channel(3), channel(5)];
}

export function rgbToHex(rgb: Rgb): string {
  const channel = (v: number) =>
    Math.round(clamp01(v) * 255)
      .toString(16)
      .padStart(2, '0');
  return `#${rgb.map(channel).join('')}`;
}

function rgbToOklab([r, g, b]: Rgb): Triple {
  const lr = toLinear(r);
  const lg = toLinear(g);
  const lb = toLinear(b);
  const l = Math.cbrt(
    0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb,
  );
  const m = Math.cbrt(
    0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb,
  );
  const s = Math.cbrt(
    0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb,
  );
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

function oklchToLinear({ l, c, h }: Oklch): Triple {
  const a = c * Math.cos((h * Math.PI) / 180);
  const b = c * Math.sin((h * Math.PI) / 180);
  const lms = [
    l + 0.3963377774 * a + 0.2158037573 * b,
    l - 0.1055613458 * a - 0.0638541728 * b,
    l - 0.0894841775 * a - 1.291485548 * b,
  ].map((v) => v ** 3);
  const [x, y, z] = lms;
  return [
    4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z,
    -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
    -0.0041960863 * x - 0.7034186147 * y + 1.707614701 * z,
  ];
}

const encode = ([r, g, b]: Triple): Rgb => [
  toGamma(clamp01(r)),
  toGamma(clamp01(g)),
  toGamma(clamp01(b)),
];

/** `h` is 0 for a colour with no usable hue. */
export function rgbToOklch(rgb: Rgb): Oklch {
  const [l, a, b] = rgbToOklab(rgb);
  const c = Math.hypot(a, b);
  if (c < ACHROMATIC) return { l, c, h: 0 };
  return { l, c, h: ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360 };
}

/** Per-channel clip, which is what browsers paint. */
export function oklchToRgbClipped(color: Oklch): Rgb {
  return encode(oklchToLinear(color));
}

/** Lowers chroma until the colour fits sRGB, keeping lightness and hue. */
export function oklchToRgbMapped(color: Oklch): Rgb {
  const fits = (c: number) =>
    oklchToLinear({ ...color, c }).every(
      (v) => v >= -GAMUT_EPSILON && v <= 1 + GAMUT_EPSILON,
    );
  if (fits(color.c)) return oklchToRgbClipped(color);
  let low = 0;
  let high = color.c;
  for (let i = 0; i < 24; i++) {
    const mid = (low + high) / 2;
    if (fits(mid)) low = mid;
    else high = mid;
  }
  return oklchToRgbClipped({ ...color, c: low });
}

/** Source-over in gamma-encoded sRGB, as browsers composite. */
export function blend(top: Rgb, alpha: number, under: Rgb): Rgb {
  const mix = (i: 0 | 1 | 2) => top[i] * alpha + under[i] * (1 - alpha);
  return [mix(0), mix(1), mix(2)];
}

function luminance([r, g, b]: Rgb): number {
  return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
}

/** WCAG 2 contrast ratio. */
export function contrast(a: Rgb, b: Rgb): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

export function oklabDistance(a: Rgb, b: Rgb): number {
  const p = rgbToOklab(a);
  const q = rgbToOklab(b);
  return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
}

/** The colour as it is painted, in steps of 1/255. */
export function quantize(rgb: Rgb): Rgb {
  const step = (v: number) => Math.round(clamp01(v) * 255) / 255;
  return [step(rgb[0]), step(rgb[1]), step(rgb[2])];
}

export function formatRgb(rgb: Rgb): string {
  return `rgb(${rgb.map((v) => Math.round(clamp01(v) * 255)).join(' ')})`;
}
