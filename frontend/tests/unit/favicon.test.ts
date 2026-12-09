import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const publicDir = resolve(import.meta.dirname, '../../public');
const asset = (name: string) => readFileSync(resolve(publicDir, name));

function pngSize(name: string): number[] {
  const png = asset(name);
  expect(png.subarray(0, 8).toString('hex')).toBe('89504e470d0a1a0a');
  return [png.readUInt32BE(16), png.readUInt32BE(20)];
}

describe('DraftForge favicon asset pack', () => {
  it.each([
    ['brand/df-icon-256.png', 256],
    ['apple-touch-icon.png', 180],
    ['logo192.png', 192],
    ['logo512.png', 512],
  ] as const)('exports %s at %i pixels', (name, size) => {
    expect(pngSize(name)).toEqual([size, size]);
  });

  it('ships matching scalable source and browser artwork', () => {
    expect(asset('favicon.svg')).toEqual(asset('brand/df-icon.svg'));
  });

  it('includes the browser fallback resolutions advertised by the manifest', () => {
    const ico = asset('favicon.ico');
    expect(ico.readUInt16LE(0)).toBe(0);
    expect(ico.readUInt16LE(2)).toBe(1);
    const sizes = Array.from({ length: ico.readUInt16LE(4) }, (_, i) => {
      const offset = 6 + i * 16;
      const width = ico[offset] || 256;
      expect(ico[offset + 1] || 256).toBe(width);
      return `${width}x${width}`;
    });
    const manifest = JSON.parse(asset('manifest.json').toString());
    const icon = manifest.icons.find(
      (entry: { src: string }) => entry.src === '/favicon.ico',
    );
    expect(sizes.sort()).toEqual(icon.sizes.split(' ').sort());
  });

  it('uses DraftForge branding and valid PNG manifest entries', () => {
    const manifest = JSON.parse(asset('manifest.json').toString());
    expect(manifest.name).toBe('DraftForge');
    expect(manifest.short_name).toBe('DraftForge');
    for (const icon of manifest.icons) {
      if (icon.type === 'image/png') {
        const size = pngSize(icon.src.slice(1));
        expect(size.join('x')).toBe(icon.sizes);
      }
    }
  });
});
