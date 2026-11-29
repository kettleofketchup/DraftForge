/**
 * Paint geometry shared by the in-page probes: how far an element paints past its border box,
 * and whether that paint spills out of the nearest ancestor that draws a visible edge.
 *
 * `installPaintGeometry` is serialised by page.evaluate() and installs `window.__layoutPaint`;
 * layoutProbe.ts and ringProbe.ts read it from there, since a serialised probe cannot import.
 */

export interface PaintExtent {
  l: number;
  r: number;
  t: number;
  b: number;
}

export interface SpillHit {
  container: Element;
  /** Painted rect after clipping by hosts inside the container. */
  painted: { x1: number; y1: number; x2: number; y2: number };
  /** e.g. `right:14.0 bottom:2.0`, px past the container's border box per side. */
  sides: string;
  px: number;
}

export interface SpillOptions {
  minPx: number;
  styleOf: (el: Element) => CSSStyleDeclaration;
  /**
   * The element's box with its resting transforms, for a forced focus/hover state. Only the
   * transform growth counts there: a focus ring over a card edge is the ring rule's concern.
   */
  rest?: { left: number; top: number; right: number; bottom: number };
}

export interface PaintGeometry {
  extentOf: (cs: CSSStyleDeclaration) => PaintExtent;
  /** Adds absolutely positioned ::before/::after paint past the border box to `e`. */
  addPseudoExtent: (
    el: Element,
    cs: CSSStyleDeclaration,
    e: PaintExtent,
    opts?: { allowHotkey?: boolean },
  ) => void;
  isVisualContainer: (
    el: Element,
    styleOf: (el: Element) => CSSStyleDeclaration,
  ) => boolean;
  spillOf: (el: Element, opts: SpillOptions) => SpillHit | null;
  /** Drops cached effective backgrounds; call once per measure. */
  reset: () => void;
}

export function installPaintGeometry(): void {
  const w = window as unknown as { __layoutPaint?: PaintGeometry };
  if (w.__layoutPaint) return;

  const alphaOf = (color: string): number => {
    if (/\btransparent\b/.test(color)) return 0;
    const fn = color.match(/[a-z]+\(([^)]*)\)/);
    if (!fn) return 1;
    const slash = fn[1].match(/\/\s*([\d.]+)(%?)/);
    if (slash) return parseFloat(slash[1]) / (slash[2] ? 100 : 1);
    const parts = fn[1].split(/[\s,]+/).filter(Boolean);
    return /^rgba?$/.test(color.match(/([a-z]+)\(/)?.[1] ?? '') &&
      parts.length >= 4
      ? parseFloat(parts[3])
      : 1;
  };

  const shadowLayers = (shadow: string): string[] => {
    const layers: string[] = [];
    let depth = 0;
    let cur = '';
    for (const ch of shadow) {
      if (ch === '(') depth += 1;
      if (ch === ')') depth -= 1;
      if (ch === ',' && depth === 0) {
        layers.push(cur);
        cur = '';
      } else cur += ch;
    }
    layers.push(cur);
    return layers;
  };

  const layerNums = (layer: string): number[] =>
    (layer.replace(/[a-z]+\([^)]*\)/g, '').match(/-?[\d.]+px/g) ?? []).map(
      parseFloat,
    );

  /** Hard-edged paint outside the border box, per side. Blurred shadows fade out and are skipped. */
  const extentOf = (cs: CSSStyleDeclaration): PaintExtent => {
    const e = { l: 0, r: 0, t: 0, b: 0 };
    if (cs.boxShadow && cs.boxShadow !== 'none') {
      for (const layer of shadowLayers(cs.boxShadow)) {
        if (/\binset\b/.test(layer) || alphaOf(layer) < 0.15) continue;
        const [x = 0, y = 0, blur = 0, spread = 0] = layerNums(layer);
        if (blur > 0 || spread <= 0) continue;
        e.l = Math.max(e.l, spread - x);
        e.r = Math.max(e.r, spread + x);
        e.t = Math.max(e.t, spread - y);
        e.b = Math.max(e.b, spread + y);
      }
    }
    const ow = parseFloat(cs.outlineWidth) || 0;
    if (cs.outlineStyle !== 'none' && ow > 0) {
      const o = ow + (parseFloat(cs.outlineOffset) || 0);
      e.l = Math.max(e.l, o);
      e.r = Math.max(e.r, o);
      e.t = Math.max(e.t, o);
      e.b = Math.max(e.b, o);
    }
    return e;
  };

  /**
   * An absolutely positioned ::before/::after painting past the border box (a hover surface, a
   * corner badge). `allowHotkey` skips the `[data-hotkey]::before` keycap, which hangs off its
   * control by design.
   */
  const addPseudoExtent = (
    el: Element,
    cs: CSSStyleDeclaration,
    e: PaintExtent,
    opts: { allowHotkey?: boolean } = {},
  ): void => {
    for (const which of ['::before', '::after']) {
      if (
        opts.allowHotkey &&
        which === '::before' &&
        el.hasAttribute('data-hotkey')
      )
        continue;
      const ps = getComputedStyle(el, which);
      if (
        ps.content === 'none' ||
        ps.content === 'normal' ||
        ps.position !== 'absolute' ||
        ps.display === 'none' ||
        ps.visibility === 'hidden' ||
        parseFloat(ps.opacity) === 0
      )
        continue;
      const off = (inset: string, border: string): number =>
        -((parseFloat(inset) || 0) + (parseFloat(border) || 0));
      e.t = Math.max(e.t, off(ps.top, cs.borderTopWidth));
      e.r = Math.max(e.r, off(ps.right, cs.borderRightWidth));
      e.b = Math.max(e.b, off(ps.bottom, cs.borderBottomWidth));
      e.l = Math.max(e.l, off(ps.left, cs.borderLeftWidth));
    }
  };

  const opaque = (color: string): boolean => !!color && alphaOf(color) > 0;

  const effectiveBg = new Map<Element, string>();
  const backgroundBehind = (
    el: Element | null,
    styleOf: (el: Element) => CSSStyleDeclaration,
  ): string => {
    const path: Element[] = [];
    let found = '';
    for (let p = el; p; p = p.parentElement) {
      const cached = effectiveBg.get(p);
      if (cached !== undefined) {
        found = cached;
        break;
      }
      path.push(p);
      const bg = styleOf(p).backgroundColor;
      if (opaque(bg)) {
        found = bg;
        break;
      }
    }
    for (const p of path) effectiveBg.set(p, found);
    return found;
  };

  const TOP = 1;
  const RIGHT = 2;
  const BOTTOM = 4;
  const LEFT = 8;
  const ALL = TOP | RIGHT | BOTTOM | LEFT;

  /**
   * The sides on which the box draws an edge a reader sees as its boundary: a visible border
   * on that side, or on every side a background unlike its parent's, a background image, a
   * hard-edged ring or an outline.
   */
  const edgesOf = (
    el: Element,
    styleOf: (el: Element) => CSSStyleDeclaration,
  ): number => {
    const cs = styleOf(el);
    let edges = 0;
    const sides = [
      ['top', TOP],
      ['right', RIGHT],
      ['bottom', BOTTOM],
      ['left', LEFT],
    ] as const;
    for (const [side, bit] of sides) {
      const width =
        parseFloat(cs.getPropertyValue(`border-${side}-width`)) || 0;
      const style = cs.getPropertyValue(`border-${side}-style`);
      const color = cs.getPropertyValue(`border-${side}-color`);
      if (width > 0 && style !== 'none' && style !== 'hidden' && opaque(color))
        edges |= bit;
    }
    if (edges === ALL) return ALL;
    if (cs.backgroundImage && cs.backgroundImage !== 'none') return ALL;
    if (
      opaque(cs.backgroundColor) &&
      cs.backgroundColor !== backgroundBehind(el.parentElement, styleOf)
    )
      return ALL;
    if (cs.boxShadow && cs.boxShadow !== 'none') {
      for (const layer of shadowLayers(cs.boxShadow)) {
        if (alphaOf(layer) < 0.15) continue;
        const [, , blur = 0, spread = 0] = layerNums(layer);
        if (blur === 0 && spread > 0) return ALL;
      }
    }
    if (cs.outlineStyle !== 'none' && (parseFloat(cs.outlineWidth) || 0) > 0)
      return ALL;
    return edges;
  };

  const isVisualContainer = (
    el: Element,
    styleOf: (el: Element) => CSSStyleDeclaration,
  ): boolean => edgesOf(el, styleOf) !== 0;

  const clips = (cs: CSSStyleDeclaration): boolean =>
    cs.overflowX !== 'visible' || cs.overflowY !== 'visible';

  /**
   * Paint past the nearest visual edge on each side: a footer with only `border-t` bounds what
   * is above it, while its left and right are judged by the card around it. An edge on a box
   * that clips belongs to the escape and ring rules. Clip hosts on the way cut the painted rect
   * first, so content scrolled out of a scroller paints nothing here.
   */
  const spillOf = (el: Element, opts: SpillOptions): SpillHit | null => {
    if (el.closest('[data-overhang]')) return null;
    const cs = opts.styleOf(el);
    if (cs.position === 'fixed') return null;
    const r = el.getBoundingClientRect();
    const e = opts.rest ? { l: 0, r: 0, t: 0, b: 0 } : extentOf(cs);
    if (!opts.rest) addPseudoExtent(el, cs, e, { allowHotkey: true });
    const box = {
      x1: Math.min(r.left, opts.rest?.left ?? r.left) - e.l,
      y1: Math.min(r.top, opts.rest?.top ?? r.top) - e.t,
      x2: Math.max(r.right, opts.rest?.right ?? r.right) + e.r,
      y2: Math.max(r.bottom, opts.rest?.bottom ?? r.bottom) + e.b,
    };
    let pending = ALL;
    const hits: Array<{ side: string; px: number; container: Element }> = [];
    for (
      let p = el.parentElement;
      p && pending && p !== document.body && p !== document.documentElement;
      p = p.parentElement
    ) {
      const pcs = opts.styleOf(p);
      if (pcs.display === 'contents') continue;
      const edges = edgesOf(p, opts.styleOf) & pending;
      if (edges) {
        pending &= ~edges;
        if (!clips(pcs)) {
          const c = p.getBoundingClientRect();
          const over: Array<[string, number, number]> = [
            ['top', TOP, c.top - box.y1],
            ['right', RIGHT, box.x2 - c.right],
            ['bottom', BOTTOM, box.y2 - c.bottom],
            ['left', LEFT, c.left - box.x1],
          ];
          for (const [side, bit, px] of over) {
            if (edges & bit && px >= opts.minPx)
              hits.push({ side, px, container: p });
          }
        }
      }
      if (clips(pcs)) {
        const pr = p.getBoundingClientRect();
        box.x1 = Math.max(box.x1, pr.left + p.clientLeft);
        box.y1 = Math.max(box.y1, pr.top + p.clientTop);
        box.x2 = Math.min(box.x2, pr.left + p.clientLeft + p.clientWidth);
        box.y2 = Math.min(box.y2, pr.top + p.clientTop + p.clientHeight);
        if (box.x2 - box.x1 < 1 || box.y2 - box.y1 < 1) return null;
      }
      if (pcs.position === 'fixed') break;
    }
    if (!hits.length) return null;
    const worst = hits.reduce((a, b) => (b.px > a.px ? b : a));
    return {
      container: worst.container,
      painted: box,
      sides: hits.map((h) => `${h.side}:${h.px.toFixed(1)}`).join(' '),
      px: Math.round(worst.px),
    };
  };

  w.__layoutPaint = {
    extentOf,
    addPseudoExtent,
    isVisualContainer,
    spillOf,
    reset: () => effectiveBg.clear(),
  };
}
