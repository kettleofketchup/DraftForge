/**
 * In-page half of the state walk: finds tab, disclosure, dialog and menu triggers, and activates
 * one the way a pointer does. fixtures/layout.ts drives it and measures each state.
 *
 * Serialised by page.evaluate(): it must close over nothing.
 */

export type WalkKind = 'tab' | 'collapse' | 'dialog' | 'menu';

/** A trigger by stable identity: React replaces controlled triggers, so nodes are re-found each time. */
export interface TriggerRef {
  kind: WalkKind;
  /** The tablist's name for tabs; '' otherwise. */
  group: string;
  /** testid, else Radix value, aria-label or text; digits normalised to `#`. */
  id: string;
  /** Tab selected, or disclosure/dialog/menu trigger expanded. */
  active: boolean;
  disabled: boolean;
}

export interface WalkConfig {
  mode: 'list' | 'activate' | 'focus' | 'overlay';
  /** Discovery scope; null = <body>. */
  scope: string | null;
  /** Triggers inside a match strictly within the scope are skipped. */
  exclude: string;
  kinds: WalkKind[];
  target?: TriggerRef;
  /** overlay: which overlays to count; `mark` tags the topmost as `data-layout-layer=<mark>`. */
  overlay?: 'dialog' | 'menu';
  mark?: string;
  /** list: also return expanded collapse/dialog/menu triggers. */
  includeOpen?: boolean;
}

export interface WalkResult {
  triggers: TriggerRef[];
  found: boolean;
  pathname: string;
  overlays: number;
}

export function layoutWalkMain(cfg: WalkConfig): WalkResult {
  const out: WalkResult = {
    triggers: [],
    found: false,
    pathname: location.pathname,
    overlays: 0,
  };
  const scope: Element | null = cfg.scope
    ? document.querySelector(cfg.scope)
    : document.body;
  if (!scope) return out;

  const visible = (el: Element): boolean => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none';
  };
  const excluded = (el: Element): boolean => {
    if (!cfg.exclude) return false;
    const m = el.closest(cfg.exclude);
    return !!m && m !== scope && scope.contains(m);
  };
  const norm = (s: string): string =>
    s.replace(/\s+/g, ' ').trim().slice(0, 48).replace(/\d+/g, '#');
  const nameOf = (el: Element): string => {
    const testid = el.getAttribute('data-testid');
    if (testid) return norm(testid);
    const radix = (el.id || '').match(/-trigger-(.+)$/);
    if (radix) return norm(radix[1]);
    const aria = el.getAttribute('aria-label');
    if (aria) return norm(aria);
    return norm(el.textContent ?? '') || el.tagName.toLowerCase();
  };
  const disabledOf = (el: Element): boolean =>
    (el as HTMLButtonElement).disabled === true ||
    el.getAttribute('aria-disabled') === 'true' ||
    el.hasAttribute('data-disabled');

  const SELECTORS: Record<Exclude<WalkKind, 'tab'>, string> = {
    collapse:
      '[aria-expanded]:not([aria-haspopup]):not([role=combobox]):not([role=tab])',
    dialog: '[aria-haspopup="dialog"]',
    menu:
      '[aria-haspopup="menu"],[data-slot=select-trigger],' +
      'button[role=combobox]:not([aria-haspopup="dialog"])',
  };

  const list = (): Array<{ ref: TriggerRef; el: Element }> => {
    const found: Array<{ ref: TriggerRef; el: Element }> = [];
    if (cfg.kinds.indexOf('tab') !== -1) {
      const unnamed = new Map<string, number>();
      scope.querySelectorAll('[role=tablist]').forEach((tl) => {
        if (excluded(tl) || !visible(tl)) return;
        let group =
          tl.getAttribute('data-testid') || tl.getAttribute('aria-label') || '';
        if (!group) {
          const n = (unnamed.get('') ?? 0) + 1;
          unnamed.set('', n);
          group = `tablist~${n}`;
        }
        const seen = new Map<string, number>();
        tl.querySelectorAll('[role=tab]').forEach((el) => {
          if (el.closest('[role=tablist]') !== tl || !visible(el)) return;
          let id = nameOf(el);
          const n = (seen.get(id) ?? 0) + 1;
          seen.set(id, n);
          if (n > 1) id = `${id}~${n}`;
          found.push({
            el,
            ref: {
              kind: 'tab',
              group: norm(group),
              id,
              active:
                el.getAttribute('aria-selected') === 'true' ||
                el.getAttribute('data-state') === 'active',
              disabled: disabledOf(el),
            },
          });
        });
      });
    }
    for (const kind of ['collapse', 'dialog', 'menu'] as const) {
      if (cfg.kinds.indexOf(kind) === -1) continue;
      const seen = new Map<string, number>();
      scope.querySelectorAll(SELECTORS[kind]).forEach((el) => {
        if (excluded(el) || !visible(el)) return;
        if (kind === 'menu' && el.getAttribute('aria-haspopup') === 'dialog')
          return;
        const id = nameOf(el);
        const n = (seen.get(id) ?? 0) + 1;
        seen.set(id, n);
        // Repeated row triggers open the same component; a virtualized list also unmounts the later ones.
        if (n > 1) return;
        const active = el.getAttribute('aria-expanded') === 'true';
        found.push({
          el,
          ref: { kind, group: '', id, active, disabled: disabledOf(el) },
        });
      });
    }
    return found;
  };

  const OVERLAYS = {
    dialog: '[role=dialog],[role=alertdialog]',
    menu: '[role=menu],[role=listbox]',
  };

  if (cfg.mode === 'overlay') {
    const open = Array.from(
      document.querySelectorAll(OVERLAYS[cfg.overlay ?? 'dialog']),
    ).filter((el) => el.getAttribute('data-state') !== 'closed' && visible(el));
    out.overlays = open.length;
    if (cfg.mark)
      open[open.length - 1]?.setAttribute('data-layout-layer', cfg.mark);
    return out;
  }

  const all = list();
  if (cfg.mode === 'list') {
    out.triggers = all
      .map((t) => t.ref)
      .filter((r) => r.kind === 'tab' || cfg.includeOpen || !r.active);
    return out;
  }

  const t = cfg.target;
  const hit = t
    ? all.find(
        (x) =>
          x.ref.kind === t.kind && x.ref.group === t.group && x.ref.id === t.id,
      )
    : undefined;
  if (!hit) return out;
  out.found = true;
  const el = hit.el as HTMLElement;

  if (cfg.mode === 'focus') {
    el.focus();
    return out;
  }

  // Radix tabs select on mousedown, menus and selects open on pointerdown, dialogs and
  // disclosures on click; el.click() alone reaches only the last two.
  const r = el.getBoundingClientRect();
  const at = {
    bubbles: true,
    cancelable: true,
    composed: true,
    clientX: r.left + r.width / 2,
    clientY: r.top + r.height / 2,
    button: 0,
  };
  const pointer = {
    ...at,
    pointerId: 1,
    pointerType: 'mouse',
    isPrimary: true,
  };
  el.dispatchEvent(new PointerEvent('pointerdown', { ...pointer, buttons: 1 }));
  el.dispatchEvent(new MouseEvent('mousedown', { ...at, buttons: 1 }));
  el.dispatchEvent(new PointerEvent('pointerup', { ...pointer, buttons: 0 }));
  el.dispatchEvent(new MouseEvent('mouseup', { ...at, buttons: 0 }));
  el.dispatchEvent(new MouseEvent('click', { ...at, buttons: 0 }));
  out.pathname = location.pathname;
  return out;
}
