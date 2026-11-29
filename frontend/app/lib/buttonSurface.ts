/**
 * Sizes the `btn-surface` hover growth (app.css) of the button under the
 * pointer: up to MAX_GROW_PX per side (less on short or narrow buttons), never
 * more than the room left inside its clip hosts and the viewport. One
 * document listener, so a Button costs nothing until it is hovered.
 */

const MAX_GROW_PX = 3;
const GROW_RATIO = 0.06;
const SIDES = ['t', 'r', 'b', 'l'] as const;
/** Sizes the target button without a pointer; the layout ring probe forces :hover over CDP. */
export const SIZE_EVENT = 'btn-surface:size';

type Side = (typeof SIDES)[number];
type Room = Record<Side, number>;

function clipRoom(el: Element, r: DOMRect): Room {
  const room: Room = {
    t: r.top,
    r: window.innerWidth - r.right,
    b: window.innerHeight - r.bottom,
    l: r.left,
  };
  for (
    let p = el.parentElement;
    p && p !== document.body;
    p = p.parentElement
  ) {
    const cs = getComputedStyle(p);
    const clipsX = cs.overflowX !== 'visible';
    const clipsY = cs.overflowY !== 'visible';
    if (!clipsX && !clipsY) continue;
    const pr = p.getBoundingClientRect();
    const left = pr.left + p.clientLeft;
    const top = pr.top + p.clientTop;
    if (clipsX) {
      room.l = Math.min(room.l, r.left - left);
      room.r = Math.min(room.r, left + p.clientWidth - r.right);
    }
    if (clipsY) {
      room.t = Math.min(room.t, r.top - top);
      room.b = Math.min(room.b, top + p.clientHeight - r.bottom);
    }
  }
  return room;
}

export function sizeButtonSurface(el: HTMLElement): void {
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  const room = clipRoom(el, r);
  const growX = Math.min(MAX_GROW_PX, r.width * GROW_RATIO);
  const growY = Math.min(MAX_GROW_PX, r.height * GROW_RATIO);
  const borders: Room = {
    t: parseFloat(cs.borderTopWidth) || 0,
    r: parseFloat(cs.borderRightWidth) || 0,
    b: parseFloat(cs.borderBottomWidth) || 0,
    l: parseFloat(cs.borderLeftWidth) || 0,
  };
  const radius = cs.borderTopLeftRadius;
  for (const s of SIDES) {
    const want = s === 't' || s === 'b' ? growY : growX;
    const grow = Math.max(0, Math.min(want, Math.floor(room[s] * 4) / 4));
    el.style.setProperty(`--btn-g${s}`, `${grow}px`);
    el.style.setProperty(`--btn-b${s}`, `${borders[s]}px`);
  }
  el.style.setProperty('--btn-radius', radius);
}

let installed = false;

export function installButtonSurface(): void {
  if (installed || typeof document === 'undefined') return;
  installed = true;
  document.addEventListener(
    'pointerover',
    (e) => {
      if (e.pointerType === 'touch') return;
      const target = e.target as Element | null;
      const el = target?.closest?.<HTMLElement>('[data-slot=button]');
      if (!el) return;
      const from = e.relatedTarget as Node | null;
      if (from && el.contains(from)) return;
      sizeButtonSurface(el);
    },
    { capture: true, passive: true },
  );
  document.addEventListener(
    SIZE_EVENT,
    (e) => {
      const el = (e.target as Element | null)?.closest?.<HTMLElement>(
        '[data-slot=button]',
      );
      if (el) sizeButtonSurface(el);
    },
    { capture: true },
  );
}
