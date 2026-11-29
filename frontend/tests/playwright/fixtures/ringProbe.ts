/**
 * In-page half of the ring-clip detector. Rings, outlines and hover/focus transforms paint
 * outside the border box, which the clip-escape probe never measures, so a control flush with a
 * scroll container's edge loses that side of its outline without any finding.
 *
 * Serialised by page.evaluate(): it must close over nothing.
 */

export type RingState = 'rest' | 'focus' | 'hover';

export interface RingClip {
  el: string;
  elKey: string;
  clip: string;
  state: RingState;
  /** e.g. `top:1.0 left:1.0`, px of paint cut per side. */
  sides: string;
}

export interface RingProbeConfig {
  /** Measure inside this subtree; null = <body>. */
  root: string | null;
  /** Subtrees skipped entirely. */
  exclude: string;
  /**
   * rest: every element. tag: mark focus and hover candidates (data-ring-focus, data-ring-hover)
   * for the caller to force their pseudo-classes. tagged: every element matching `target`,
   * reported as `state`. untag: clear the marks.
   */
  mode: 'rest' | 'tag' | 'tagged' | 'untag';
  target?: string;
  state?: RingState;
  minCutPx: number;
  maxControls: number;
}

export interface RingProbeResult {
  clips: RingClip[];
  checked: number;
  tagged?: { focus: number; hover: number };
}

export function ringProbeMain(cfg: RingProbeConfig): RingProbeResult {
  const root: Element | null = cfg.root
    ? document.querySelector(cfg.root)
    : document.body;
  if (!root) return { clips: [], checked: 0 };

  const anchorName = (el: Element): string | null => {
    const testid = el.getAttribute('data-testid');
    if (testid) return `@${testid}`;
    const id = el.id;
    if (id && !id.includes(':') && !id.startsWith('radix-')) return `#${id}`;
    return null;
  };
  const domPath = (el: Element): string => {
    const parts: number[] = [];
    let cur: Element | null = el;
    let anchor = '';
    while (cur && cur !== document.body && parts.length < 24) {
      const parent: Element | null = cur.parentElement;
      if (!parent) break;
      parts.push(Array.prototype.indexOf.call(parent.children, cur));
      const named = parent === document.body ? null : anchorName(parent);
      if (named) {
        anchor = named;
        break;
      }
      cur = parent;
    }
    return `${anchor}/${parts.reverse().join('.')}`;
  };
  const key = (el: Element): string => {
    const testid = el.getAttribute('data-testid') ?? '';
    const cls = (el.getAttribute('class') ?? '').trim().split(/\s+/)[0] ?? '';
    return `${el.tagName.toLowerCase()}|${testid}|${cls}|${domPath(el)}`;
  };
  const label = (el: Element): string => {
    const text = (el.getAttribute('aria-label') || el.textContent || '')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 40);
    const testid = el.getAttribute('data-testid');
    return `<${el.tagName.toLowerCase()}${testid ? ` data-testid="${testid}"` : ''}>${text}`;
  };

  const alphaOf = (shadow: string): number => {
    if (/\btransparent\b/.test(shadow)) return 0;
    const fn = shadow.match(/[a-z]+\(([^)]*)\)/);
    if (!fn) return 1;
    const slash = fn[1].match(/\/\s*([\d.]+)(%?)/);
    if (slash) return parseFloat(slash[1]) / (slash[2] ? 100 : 1);
    const parts = fn[1].split(/[\s,]+/).filter(Boolean);
    return /^rgba?$/.test(shadow.match(/([a-z]+)\(/)?.[1] ?? '') &&
      parts.length >= 4
      ? parseFloat(parts[3])
      : 1;
  };

  /** Hard-edged paint outside the border box, per side. Blurred shadows fade out and are skipped. */
  const extentOf = (
    cs: CSSStyleDeclaration,
  ): { l: number; r: number; t: number; b: number } => {
    const e = { l: 0, r: 0, t: 0, b: 0 };
    if (cs.boxShadow && cs.boxShadow !== 'none') {
      let depth = 0;
      let cur = '';
      const layers: string[] = [];
      for (const ch of cs.boxShadow) {
        if (ch === '(') depth += 1;
        if (ch === ')') depth -= 1;
        if (ch === ',' && depth === 0) {
          layers.push(cur);
          cur = '';
        } else cur += ch;
      }
      layers.push(cur);
      for (const layer of layers) {
        if (/\binset\b/.test(layer) || alphaOf(layer) < 0.15) continue;
        const nums = (
          layer.replace(/[a-z]+\([^)]*\)/g, '').match(/-?[\d.]+px/g) ?? []
        ).map(parseFloat);
        const [x = 0, y = 0, blur = 0, spread = 0] = nums;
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

  /** An absolutely positioned ::before/::after painting past the border box (a hover surface, a corner badge). */
  const addPseudoExtent = (
    el: Element,
    cs: CSSStyleDeclaration,
    e: { l: number; r: number; t: number; b: number },
  ): void => {
    for (const which of ['::before', '::after']) {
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

  const moved = (cs: CSSStyleDeclaration): boolean =>
    cs.transform !== 'none' ||
    cs.scale !== 'none' ||
    cs.translate !== 'none' ||
    cs.rotate !== 'none';

  const transformLike = (cs: CSSStyleDeclaration): boolean =>
    moved(cs) ||
    cs.filter !== 'none' ||
    cs.perspective !== 'none' ||
    /paint|strict|content/.test(cs.contain) ||
    /transform|filter/.test(cs.willChange);

  interface Host {
    el: Element;
    /** Visible padding box. */
    l: number;
    t: number;
    r: number;
    b: number;
    /** Scrolling axes are judged against the scrolled content's extent, not the visible window. */
    sx: boolean;
    sy: boolean;
    cl: number;
    ct: number;
    cr: number;
    cb: number;
  }

  /** Clip hosts that really clip `el`, honouring absolute/fixed containing blocks. <body>/<html> never do. */
  const hostsOf = (el: Element): Host[] => {
    const out: Host[] = [];
    let mode = getComputedStyle(el).position;
    for (
      let p = el.parentElement;
      p && p !== document.body && p !== document.documentElement;
      p = p.parentElement
    ) {
      const cs = getComputedStyle(p);
      const isBlock =
        mode === 'fixed'
          ? transformLike(cs)
          : mode === 'absolute'
            ? cs.position !== 'static' || transformLike(cs)
            : true;
      if (!isBlock) continue;
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const r = p.getBoundingClientRect();
        const l = r.left + p.clientLeft;
        const t = r.top + p.clientTop;
        out.push({
          el: p,
          l,
          t,
          r: l + p.clientWidth,
          b: t + p.clientHeight,
          sx: /auto|scroll/.test(cs.overflowX),
          sy: /auto|scroll/.test(cs.overflowY),
          cl: l - p.scrollLeft,
          ct: t - p.scrollTop,
          cr: l - p.scrollLeft + p.scrollWidth,
          cb: t - p.scrollTop + p.scrollHeight,
        });
      }
      mode = cs.position === 'sticky' ? 'static' : cs.position;
    }
    return out;
  };

  const TF = ['transform', 'scale', 'translate', 'rotate'] as const;
  const REST_TF = 'data-ring-rest';
  const tfOf = (cs: CSSStyleDeclaration): string[] =>
    TF.map((p) => cs.getPropertyValue(p));

  /**
   * The box with the transforms the element has at rest (recorded by `tag`), so hover/focus
   * growth is measured against it. A transform that only positions the element (React Flow
   * nodes) is the same at rest and is not growth.
   */
  const restRect = (el: Element, cs: CSSStyleDeclaration): DOMRect => {
    const recorded = el.getAttribute(REST_TF);
    const now = tfOf(cs);
    if (
      !recorded ||
      recorded === JSON.stringify(now) ||
      !(el instanceof HTMLElement || el instanceof SVGElement)
    )
      return el.getBoundingClientRect();
    const rest = JSON.parse(recorded) as string[];
    const st = el.style;
    const saved = st.cssText;
    TF.forEach((p, i) => st.setProperty(p, rest[i] || 'none', 'important'));
    const r = el.getBoundingClientRect();
    st.cssText = saved;
    return r;
  };

  const check = (el: Element, state: RingState): RingClip | null => {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return null;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.opacity === '0') return null;
    const e = extentOf(cs);
    addPseudoExtent(el, cs, e);
    const box = state === 'rest' ? r : restRect(el, cs);
    const grown = Math.max(
      box.left - r.left,
      r.right - box.right,
      box.top - r.top,
      r.bottom - box.bottom,
    );
    if (Math.max(e.l, e.r, e.t, e.b, grown) < cfg.minCutPx) return null;
    // Past a scroller, its own window clips the axis it scrolls; outer hosts cannot cut there.
    let scrolledX = false;
    let scrolledY = false;
    for (const h of hostsOf(el)) {
      // Scrolling axes are judged against the scrolled content, so nothing needs scrolling into
      // view and a cut that scrolling would reveal is not reported.
      const L = scrolledX ? -Infinity : h.sx ? h.cl : h.l;
      const R = scrolledX ? Infinity : h.sx ? h.cr : h.r;
      const T = scrolledY ? -Infinity : h.sy ? h.ct : h.t;
      const B = scrolledY ? Infinity : h.sy ? h.cb : h.b;
      scrolledX ||= h.sx;
      scrolledY ||= h.sy;
      const inside =
        box.left >= L - 0.5 &&
        box.right <= R + 0.5 &&
        box.top >= T - 0.5 &&
        box.bottom <= B + 0.5;
      // Scrolled out of this host, or the box itself overflows (the clip-escape probe's job):
      // hosts further out cannot be judged either.
      if (!inside) return null;
      const cut: Array<[string, number]> = [
        ['top', T - (r.top - e.t)],
        ['right', r.right + e.r - R],
        ['bottom', r.bottom + e.b - B],
        ['left', L - (r.left - e.l)],
      ];
      const sides = cut.filter(([, v]) => v >= cfg.minCutPx);
      if (sides.length) {
        return {
          el: label(el),
          elKey: key(el),
          clip: label(h.el),
          state,
          sides: sides.map(([s, v]) => `${s}:${v.toFixed(1)}`).join(' '),
        };
      }
    }
    return null;
  };

  const excluded = (el: Element): boolean =>
    !!cfg.exclude && !!el.closest(cfg.exclude);

  const MARKS = ['data-ring-focus', 'data-ring-hover', REST_TF];
  if (cfg.mode === 'untag') {
    for (const m of MARKS)
      document
        .querySelectorAll(`[${m}]`)
        .forEach((el) => el.removeAttribute(m));
    return { clips: [], checked: 0 };
  }

  const sweep = (els: ArrayLike<Element>, state: RingState): RingClip[] => {
    const clips: RingClip[] = [];
    for (let i = 0; i < els.length; i += 1) {
      if (excluded(els[i])) continue;
      const hit = check(els[i], state);
      if (hit) clips.push(hit);
    }
    return clips;
  };

  if (cfg.mode === 'rest') {
    const all = root.querySelectorAll('*');
    return { clips: sweep(all, 'rest'), checked: all.length };
  }

  if (cfg.mode === 'tagged') {
    const els = cfg.target ? root.querySelectorAll(cfg.target) : [];
    return { clips: sweep(els, cfg.state ?? 'rest'), checked: els.length };
  }

  // tag
  const visible = (el: Element): boolean => {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none';
  };
  // Repeated rows (player cards, list items) share styles and position in their row: a few of
  // each are enough, and keep long pages inside the time budget.
  const perSignature = new Map<string, number>();
  const take = (el: Element): boolean => {
    const sig = `${el.tagName}|${el.getAttribute('class') ?? ''}|${el.parentElement?.getAttribute('class') ?? ''}`;
    const n = perSignature.get(sig) ?? 0;
    if (n >= 3) return false;
    perSignature.set(sig, n + 1);
    return true;
  };

  const focusables = root.querySelectorAll(
    'button, a[href], input:not([type=hidden]), select, textarea, [role=combobox], [role=tab], [role=switch], [role=checkbox], [role=radio], [tabindex]:not([tabindex="-1"])',
  );
  let focusN = 0;
  for (const el of Array.from(focusables)) {
    if (focusN >= cfg.maxControls) break;
    if (excluded(el) || !visible(el) || (el as HTMLButtonElement).disabled)
      continue;
    if (!take(el)) continue;
    el.setAttribute('data-ring-focus', '');
    el.setAttribute(REST_TF, JSON.stringify(tfOf(getComputedStyle(el))));
    focusN += 1;
  }

  // Elements a :hover rule gives outer paint or a transform.
  const selectors = new Set<string>();
  const PSEUDO = /::?(before|after)\b/g;
  const touches = (style: CSSStyleDeclaration, selector: string): boolean => {
    const onPseudo = /::?(before|after)\b/.test(selector);
    for (let i = 0; i < style.length; i += 1) {
      const name = style[i];
      if (name.endsWith('-color')) continue;
      if (onPseudo && /^(top|right|bottom|left|inset)/.test(name)) return true;
      if (
        /^(box-shadow|outline|transform|scale|translate|rotate|--tw-(inset-)?ring|--tw-shadow|--tw-scale|--tw-translate|--tw-rotate)/.test(
          name,
        )
      )
        return true;
    }
    return false;
  };
  const visit = (rules: CSSRuleList, parent: string | null): void => {
    for (let i = 0; i < rules.length; i += 1) {
      const rule = rules[i];
      if (rule instanceof CSSStyleRule) {
        const own = rule.selectorText;
        const full = parent
          ? own.includes('&')
            ? own.split('&').join(`:is(${parent})`)
            : `:is(${parent}) ${own}`
          : own;
        if (full.includes(':hover') && touches(rule.style, full))
          selectors.add(full.split(':hover').join('').replace(PSEUDO, ''));
        if (rule.cssRules?.length) visit(rule.cssRules, full);
      } else if (
        parent &&
        !('selectorText' in rule) &&
        'style' in rule &&
        (rule as CSSStyleRule).style
      ) {
        // CSSNestedDeclarations: bare declarations nested in a group inside a style rule, which
        // is how Tailwind v4 emits `.hover\:x { &:hover { @media (hover: hover) { ... } } }`.
        if (
          parent.includes(':hover') &&
          touches((rule as CSSStyleRule).style, parent)
        )
          selectors.add(parent.split(':hover').join('').replace(PSEUDO, ''));
      } else if ('cssRules' in rule && (rule as CSSGroupingRule).cssRules) {
        visit((rule as CSSGroupingRule).cssRules, parent);
      }
    }
  };
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      visit(sheet.cssRules, null);
    } catch {
      // cross-origin sheet
    }
  }
  perSignature.clear();
  let hoverN = 0;
  for (const sel of selectors) {
    let found: NodeListOf<Element>;
    try {
      found = root.querySelectorAll(sel);
    } catch {
      continue; // only valid with its pseudo-class
    }
    for (const el of Array.from(found)) {
      if (hoverN >= cfg.maxControls) break;
      if (el.hasAttribute('data-ring-hover')) continue;
      if (excluded(el) || !visible(el) || !take(el)) continue;
      el.setAttribute('data-ring-hover', '');
      el.setAttribute(REST_TF, JSON.stringify(tfOf(getComputedStyle(el))));
      // Forced :hover sends no pointerover; let the app size the button's hover surface.
      el.dispatchEvent(new CustomEvent('btn-surface:size', { bubbles: true }));
      hoverN += 1;
    }
  }
  return { clips: [], checked: 0, tagged: { focus: focusN, hover: hoverN } };
}
