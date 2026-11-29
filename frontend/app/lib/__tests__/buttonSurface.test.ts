// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { sizeButtonSurface } from '~/lib/buttonSurface';

function rect(
  left: number,
  top: number,
  width: number,
  height: number,
): DOMRect {
  return {
    left,
    top,
    width,
    height,
    right: left + width,
    bottom: top + height,
    x: left,
    y: top,
    toJSON: () => ({}),
  } as DOMRect;
}

function place(el: Element, r: DOMRect): void {
  vi.spyOn(el, 'getBoundingClientRect').mockReturnValue(r);
}

function grows(el: HTMLElement): Record<string, string> {
  return Object.fromEntries(
    ['t', 'r', 'b', 'l'].map((s) => [
      s,
      el.style.getPropertyValue(`--btn-g${s}`),
    ]),
  );
}

afterEach(() => {
  document.body.innerHTML = '';
  vi.restoreAllMocks();
});

describe('sizeButtonSurface', () => {
  it('grows up to 3px per side, less on a short button', () => {
    const btn = document.createElement('button');
    document.body.append(btn);
    place(btn, rect(100, 100, 140, 36));
    sizeButtonSurface(btn);
    expect(grows(btn)).toEqual({
      t: '2.16px',
      r: '3px',
      b: '2.16px',
      l: '3px',
    });
  });

  it('only grows into the room its clip host leaves', () => {
    const host = document.createElement('div');
    host.style.overflowX = 'hidden';
    host.style.overflowY = 'hidden';
    const btn = document.createElement('button');
    host.append(btn);
    document.body.append(host);
    place(host, rect(100, 100, 300, 200));
    Object.defineProperty(host, 'clientWidth', { value: 300 });
    Object.defineProperty(host, 'clientHeight', { value: 200 });
    // Flush with the host's left edge, 1.5px from its right edge.
    place(btn, rect(100, 150, 298.5, 40));
    sizeButtonSurface(btn);
    expect(grows(btn)).toEqual({
      t: '2.4px',
      r: '1.5px',
      b: '2.4px',
      l: '0px',
    });
  });

  it('records border widths and radius for the clone', () => {
    const btn = document.createElement('button');
    btn.style.border = '1px solid red';
    btn.style.borderTopLeftRadius = '6px';
    document.body.append(btn);
    place(btn, rect(50, 50, 100, 36));
    sizeButtonSurface(btn);
    expect(btn.style.getPropertyValue('--btn-bl')).toBe('1px');
    expect(btn.style.getPropertyValue('--btn-radius')).toBe('6px');
  });
});
