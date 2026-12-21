import {
  expect,
  type Locator,
  type Page,
  type Request,
  type TestInfo,
} from '@playwright/test';

import knownFindingsData from '../layout-known-findings.json' with { type: 'json' };
import { layoutProbeMain } from './layoutProbe';
import {
  layoutWalkMain,
  type TriggerRef,
  type WalkConfig,
  type WalkKind,
  type WalkResult,
} from './layoutWalk';
import { installPaintGeometry } from './paintGeometry';
import {
  ringProbeMain,
  type RingClip,
  type RingProbeConfig,
  type RingSpill,
} from './ringProbe';

export type { WalkKind } from './layoutWalk';
export type { RingClip, RingSpill } from './ringProbe';

/**
 * Playwright half of the layout detector: orchestration, reporting and the quarantine.
 * The in-page measuring lives in layoutProbe.ts, whose types mirror these structurally.
 */

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Collision {
  a: string;
  b: string;
  /** Text-free identity; the stability window and the quarantine key on it. */
  keyA: string;
  keyB: string;
  area: number;
}

export interface Escape {
  el: string;
  elKey: string;
  clip: string;
  /** The part of el's line box outside the clip rect. */
  escaped: Rect;
  probe: { x: number; y: number };
  hit: string;
  via: 'self' | 'descendant' | 'pointer-events-none-ancestor';
}

/** Paint past the border box of the nearest ancestor that draws an edge and does not clip. */
export interface Spill {
  el: string;
  elKey: string;
  container: string;
  /** px past the container per side, e.g. `right:14.0`. */
  sides: string;
  px: number;
}

export interface StateFinding {
  /** 'base' | 'scroll:<label>@<fraction>' | a walk state such as 'tab:<id>' */
  state: string;
  collisions: Collision[];
  escapes: Escape[];
  spills: Spill[];
}

export interface StateRecord {
  state: string;
  candidates: number;
  escapeCandidates: number;
  spillCandidates: number;
  elapsedMs: number;
  /** 'busy' = skeleton / aria-busy / loading <img>: recorded, not measured. */
  settled: 'stable' | 'capped' | 'busy';
  findings: number;
  restabilised: boolean;
}

/** How much the probe looked at, so an empty result can be told apart from a blind one. */
export interface LayoutLedger {
  candidates: number;
  escapeCandidates: number;
  spillCandidates: number;
  scrollContainers: number;
  scrollContainersProbed: number;
  statesExercised: string[];
  statesSkipped: string[];
  statesUnsettled: string[];
  disconnectedAtRestore: string[];
  geometricEscapes: number;
  unprobeable: number;
  budgetExceededMs: number | null;
  navbarHeightPx: number;
  timersDeferred: number;
}

export interface LayoutReport {
  viewport: { width: number; height: number };
  docOverflow: number;
  /** Only states with findings; `states` has every state attempted. */
  findings: StateFinding[];
  states: StateRecord[];
  ledger: LayoutLedger;
  debugKeys?: {
    candidates: string[];
    geometricEscapes: string[];
    spillCandidates: string[];
  };
  /** Rings, outlines and hover/focus growth cut by a clip host; set when `rings` is swept. */
  rings?: RingClip[];
  /** Findings outside the probe's state list: forced-state spills, overflow, derails. */
  extra?: ExtraFinding[];
}

export interface ExtraFinding {
  state: string;
  kind: 'spill' | 'overflow' | 'derailed';
  findingKey: string;
  text: string;
}

export interface ProbeConfig {
  minOverlapArea: number;
  minEscapeArea: number;
  scrollFractions: number[];
  maxScrollContainers: number;
  budgetMs: number;
  settleCapMs: number;
  /** How long a state may stay busy (skeleton, aria-busy, loading image) before it is recorded unsettled. */
  busyCapMs: number;
  stabilityMs: number;
  /** Minimum quiet time before the base measure; set after a viewport change. */
  baseQuietMs: number;
  states: Array<'scroll'>;
  debugKeys: boolean;
  root: string | null;
  exclude: string;
  statePrefix: string;
  spill: boolean;
  minSpillPx: number;
}

export interface SweepOptions extends Partial<ProbeConfig> {
  viewports: Array<{ width: number; height: number }>;
  /** Throw on a budget overrun instead of recording skipped states. */
  budgetIsFatal?: boolean;
  /** Also sweep rings at rest, focused and hovered (sweepRings) at each viewport. */
  rings?: boolean;
}

/** A quarantined finding: known, owned, and tracked by an issue. */
export interface KnownFinding {
  /** The AuditRoute name (a pattern such as `/events/:eventId`), never a resolved path. */
  route: string;
  viewport: string;
  state: string;
  kind: FindingKind;
  /** collision: `${keyA} ${keyB}`; escape, ring and spill: elKey; overflow: `document`; derailed: trigger id. */
  findingKey: string;
  owner: string;
  issue: string;
  note: string;
  added: string;
  /** The only exemption from the stale check. */
  intermittent?: boolean;
}

export type FindingKind =
  | 'collision'
  | 'escape'
  | 'ring'
  | 'spill'
  | 'overflow'
  | 'derailed';

export interface Viewport {
  width: number;
  height: number;
}

/** Phone, tablet portrait, desktop: every auditLayout call sweeps these unless told otherwise. */
export const AUDIT_VIEWPORTS: Viewport[] = [
  { width: 375, height: 667 },
  { width: 768, height: 1024 },
  { width: 1440, height: 900 },
];

export const KILL_ANIMATIONS =
  '*,*::before,*::after{animation:none!important;transition:none!important}';

const DEFAULTS: ProbeConfig = {
  // 64 = lucide `X` at size-4 (8x8); 256 = a 16x16 escape floor.
  minOverlapArea: 64,
  minEscapeArea: 256,
  scrollFractions: [0.5, 1],
  maxScrollContainers: 3,
  budgetMs: 6000,
  settleCapMs: 800,
  busyCapMs: 5000,
  stabilityMs: 300,
  baseQuietMs: 0,
  states: [],
  debugKeys: false,
  root: null,
  exclude: '',
  statePrefix: '',
  spill: true,
  minSpillPx: 2,
};

/** Installs the shared paint geometry the probes read; a navigation drops it. */
async function ensurePaint(page: Page): Promise<void> {
  await page.evaluate(installPaintGeometry);
}

interface LayoutProbeGlobals {
  __layoutPrepared?: boolean;
  __layoutDeferred?: number;
  __layoutFreeze?: () => void;
  __layoutThaw?: () => void;
}

/**
 * Call once per document, after navigation and before any measurement. Installs a gate the
 * probe closes while it measures a state: timers of 250ms or more scheduled while closed are
 * held and started when it reopens, so polling cannot move boxes mid-measure and nothing
 * (query retries, debounced handlers) is lost for the rest of the page's life.
 */
export async function prepareLayoutProbe(page: Page): Promise<void> {
  await expect(page.getByTestId('nav-root')).toBeVisible({ timeout: 30_000 });
  await page.addStyleTag({ content: KILL_ANIMATIONS });

  await page.evaluate(() => {
    const w = window as unknown as LayoutProbeGlobals;
    if (w.__layoutPrepared) return;
    w.__layoutPrepared = true;
    w.__layoutDeferred = 0;

    interface Held {
      fn: TimerHandler;
      ms: number;
      args: unknown[];
      repeat: boolean;
      real: number | null;
      cancelled: boolean;
    }
    const realTimeout = window.setTimeout.bind(window);
    const realInterval = window.setInterval.bind(window);
    const realClearTimeout = window.clearTimeout.bind(window);
    const realClearInterval = window.clearInterval.bind(window);
    const held = new Map<number, Held>();
    let frozen = false;
    let fake = 1 << 24;

    const start = (h: Held): void => {
      h.real = h.repeat
        ? realInterval(h.fn, h.ms, ...h.args)
        : realTimeout(h.fn, h.ms, ...h.args);
    };
    const schedule = (
      fn: TimerHandler,
      ms: number | undefined,
      args: unknown[],
      repeat: boolean,
    ): number => {
      if (!frozen || (ms ?? 0) < 250) {
        return repeat
          ? realInterval(fn, ms, ...args)
          : realTimeout(fn, ms, ...args);
      }
      w.__layoutDeferred! += 1;
      fake += 1;
      held.set(fake, {
        fn,
        ms: ms ?? 0,
        args,
        repeat,
        real: null,
        cancelled: false,
      });
      return fake;
    };
    const clear = (id: number | undefined, repeat: boolean): void => {
      const h = id === undefined ? undefined : held.get(id);
      if (!h) {
        if (repeat) realClearInterval(id);
        else realClearTimeout(id);
        return;
      }
      h.cancelled = true;
      if (h.real !== null)
        (h.repeat ? realClearInterval : realClearTimeout)(h.real);
      held.delete(id!);
    };

    window.setTimeout = ((fn: TimerHandler, ms?: number, ...a: unknown[]) =>
      schedule(fn, ms, a, false)) as typeof window.setTimeout;
    window.setInterval = ((fn: TimerHandler, ms?: number, ...a: unknown[]) =>
      schedule(fn, ms, a, true)) as typeof window.setInterval;
    window.clearTimeout = ((id?: number) =>
      clear(id, false)) as typeof window.clearTimeout;
    window.clearInterval = ((id?: number) =>
      clear(id, true)) as typeof window.clearInterval;

    w.__layoutFreeze = () => {
      frozen = true;
    };
    w.__layoutThaw = () => {
      frozen = false;
      // Entries stay mapped after starting so clearTimeout/clearInterval on the handed-out id
      // still reaches the real timer.
      for (const h of held.values()) {
        if (!h.cancelled && h.real === null) start(h);
      }
    };
  });

  await expect(page.getByTestId('nav-root')).toBeVisible({ timeout: 5_000 });
}

/** The `base` state's collisions at the current viewport. */
export async function collisions(
  page: Page,
  minArea = DEFAULTS.minOverlapArea,
): Promise<Collision[]> {
  const report = await sweepLayoutOnce(page, { minOverlapArea: minArea });
  return report.findings.find((f) => f.state === 'base')?.collisions ?? [];
}

/** The `base` state's clip escapes at the current viewport. */
export async function clipEscapes(
  page: Page,
  minArea = DEFAULTS.minEscapeArea,
): Promise<Escape[]> {
  const report = await sweepLayoutOnce(page, { minEscapeArea: minArea });
  return report.findings.find((f) => f.state === 'base')?.escapes ?? [];
}

export async function sweepLayoutOnce(
  page: Page,
  opts: Partial<ProbeConfig> = {},
): Promise<LayoutReport> {
  await ensurePaint(page);
  return page.evaluate(layoutProbeMain, { ...DEFAULTS, ...opts });
}

/**
 * One probe per viewport on the same document. The first viewport must match the page's
 * current size; later ones are reached with setViewportSize.
 */
export async function sweepLayout(
  page: Page,
  opts: SweepOptions,
): Promise<LayoutReport[]> {
  const { viewports, budgetIsFatal, rings, ...probeOpts } = opts;
  const cfg: ProbeConfig = { ...DEFAULTS, ...probeOpts };
  const out: LayoutReport[] = [];
  for (let i = 0; i < viewports.length; i += 1) {
    const vp = viewports[i];
    if (i > 0) await page.setViewportSize(vp);
    await ensurePaint(page);
    // After a resize, wait out debounced resize/media-query handlers before measuring.
    const report: LayoutReport = await page.evaluate(layoutProbeMain, {
      ...cfg,
      baseQuietMs: i > 0 ? 400 : cfg.baseQuietMs,
    });
    if (budgetIsFatal && report.ledger.budgetExceededMs !== null) {
      throw new Error(
        `layout probe exceeded ${cfg.budgetMs}ms at ${vp.width}x${vp.height}`,
      );
    }
    if (rings) report.rings = await sweepRings(page);
    out.push(report);
  }
  return out;
}

/** A report carrying only ring findings, so a dialog sweep shares partitionFindings and formatReports. */
export function ringOnlyReport(
  viewport: { width: number; height: number },
  rings: RingClip[],
): LayoutReport {
  return {
    viewport,
    docOverflow: 0,
    findings: [],
    states: [],
    ledger: {
      candidates: 0,
      escapeCandidates: 0,
      spillCandidates: 0,
      scrollContainers: 0,
      scrollContainersProbed: 0,
      statesExercised: [],
      statesSkipped: [],
      statesUnsettled: [],
      disconnectedAtRestore: [],
      geometricEscapes: 0,
      unprobeable: 0,
      budgetExceededMs: null,
      navbarHeightPx: 0,
      timersDeferred: 0,
    },
    rings,
  };
}

/** Fails when `inner`'s border box reaches past `outer`'s (and the viewport) by more than half a pixel. */
export async function expectBoxInside(
  inner: Locator,
  outer: Locator,
  label: string,
): Promise<void> {
  const [a, b] = await Promise.all([inner.boundingBox(), outer.boundingBox()]);
  if (!a || !b) throw new Error(`${label}: no bounding box`);
  const vw = await inner.page().evaluate(() => window.innerWidth);
  const where = `${label}: x=${a.x} w=${a.width} inside x=${b.x} w=${b.width} (viewport ${vw})`;
  expect(a.x, where).toBeGreaterThanOrEqual(Math.max(b.x, 0) - 0.5);
  expect(a.x + a.width, where).toBeLessThanOrEqual(
    Math.min(b.x + b.width, vw) + 0.5,
  );
}

/** Overlays sit above the page by design; a route sweep leaves them to the dialog audit. */
export const RING_EXCLUDE =
  '[role=dialog],[role=alertdialog],[data-slot=tooltip-content],' +
  '[data-slot=popover-content],[data-slot=select-content],[data-slot=hover-card-content]';

export interface RingSweepOptions {
  /** Subtree to measure; null = <body>. */
  root?: string | null;
  /** Skipped subtrees; one matching the root or an ancestor of it does not apply. */
  exclude?: string;
  /** Cap per state on focused and hovered controls. */
  maxControls?: number;
  /** Also report forced focus/hover paint spilling its visual container; 0 = off. */
  minSpillPx?: number;
}

/**
 * Rings, outlines and hover/focus transforms cut by a clip host: at rest, then with every
 * control's :focus-visible and every :hover-grown element's :hover forced over CDP. Forcing
 * never really focuses, clicks or moves the pointer, so nothing activates (a Radix tab selects
 * on focus), navigates, or opens a hover card, and every target is measured in one pass.
 * Forced :hover does not reach a `group-hover` ancestor. Focus and hover findings already
 * present at rest are dropped; a rest finding must survive a re-measure.
 */
export async function sweepRings(
  page: Page,
  opts: RingSweepOptions = {},
): Promise<RingClip[]> {
  return (await sweepRingsAndSpills(page, opts)).clips;
}

/** sweepRings, plus forced focus/hover spills when `minSpillPx` is set. */
export async function sweepRingsAndSpills(
  page: Page,
  opts: RingSweepOptions = {},
): Promise<{ clips: RingClip[]; spills: RingSpill[] }> {
  await page.addStyleTag({ content: KILL_ANIMATIONS });
  await ensurePaint(page);
  const base: RingProbeConfig = {
    root: opts.root ?? null,
    exclude: opts.exclude ?? RING_EXCLUDE,
    mode: 'rest',
    minCutPx: 0.75,
    maxControls: opts.maxControls ?? 400,
    minSpillPx: 0,
  };
  const first = await page.evaluate(ringProbeMain, base);
  let rest = first.clips;
  if (rest.length) {
    await page.waitForTimeout(300);
    const again = new Set(
      (await page.evaluate(ringProbeMain, base)).clips.map((c) => c.elKey),
    );
    rest = rest.filter((c) => again.has(c.elKey));
  }
  const atRest = new Set(rest.map((c) => c.elKey));

  await page.evaluate(ringProbeMain, { ...base, mode: 'tag' as const });
  const cdp = await page.context().newCDPSession(page);
  const forced: RingClip[] = [];
  const forcedSpills: RingSpill[] = [];
  try {
    await cdp.send('DOM.enable');
    await cdp.send('CSS.enable');
    const { root } = await cdp.send('DOM.getDocument', { depth: 0 });
    const passes: Array<[string, RingClip['state'], string[]]> = [
      ['data-ring-focus', 'focus', ['focus', 'focus-visible']],
      ['data-ring-hover', 'hover', ['hover']],
    ];
    for (const [mark, state, pseudo] of passes) {
      const { nodeIds } = await cdp.send('DOM.querySelectorAll', {
        nodeId: root.nodeId,
        selector: `[${mark}]`,
      });
      const force = (classes: string[]) =>
        Promise.all(
          nodeIds.map((nodeId) =>
            cdp.send('CSS.forcePseudoState', {
              nodeId,
              forcedPseudoClasses: classes,
            }),
          ),
        );
      await force(pseudo);
      const res = await page.evaluate(ringProbeMain, {
        ...base,
        mode: 'tagged' as const,
        target: `[${mark}]`,
        state,
        minSpillPx: opts.minSpillPx ?? 0,
      });
      await force([]);
      forced.push(...res.clips);
      forcedSpills.push(...res.spills);
    }
  } finally {
    await cdp.detach().catch(() => {});
    await page.evaluate(ringProbeMain, { ...base, mode: 'untag' as const });
  }

  const seen = new Set<string>();
  const clips = [...rest, ...forced].filter((c) => {
    if (c.state !== 'rest' && atRest.has(c.elKey)) return false;
    const id = `${c.state} ${c.elKey}`;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
  const spillSeen = new Set<string>();
  const spills = forcedSpills.filter((s) => {
    if (spillSeen.has(s.elKey)) return false;
    spillSeen.add(s.elKey);
    return true;
  });
  return { clips, spills };
}

function fmtRect(r: Rect): string {
  return `x=${Math.round(r.x)} y=${Math.round(r.y)} w=${Math.round(r.width)} h=${Math.round(r.height)}`;
}

export function formatReports(
  reports: LayoutReport[],
  quarantined?: Array<{
    state: string;
    kind: string;
    findingKey: string;
    issue: string;
  }>,
): string {
  const lines: string[] = [];
  if (reports.length === 0) lines.push('no layout reports were produced');

  for (const r of reports) {
    lines.push(`${r.viewport.width}x${r.viewport.height}`);
    if (r.findings.length === 0 && !r.rings?.length && !r.extra?.length)
      lines.push('  no findings');
    for (const state of r.findings) {
      lines.push(`  state ${state.state}`);
      for (const c of state.collisions) {
        lines.push(`    collision  ${c.area}px²  ${c.a}`);
        lines.push(`                   over  ${c.b}`);
      }
      for (const e of state.escapes) {
        lines.push(`    escape     ${e.el}  escapes  ${e.clip}`);
        lines.push(
          `               escaped rect  ${fmtRect(e.escaped)}   ` +
            `probe (${Math.round(e.probe.x)},${Math.round(e.probe.y)})  hit ${e.via}  ${e.hit}`,
        );
      }
      for (const s of state.spills ?? []) {
        lines.push(
          `    spill      ${s.el}  past ${s.sides}  of  ${s.container}`,
        );
        lines.push(`               key ${s.elKey}`);
      }
    }
    for (const x of r.extra ?? []) {
      lines.push(`    ${x.kind.padEnd(10)} ${x.state}  ${x.text}`);
    }
    for (const ring of r.rings ?? []) {
      lines.push(
        `    ring       ${ring.state}  ${ring.el}  cut ${ring.sides}  by  ${ring.clip}`,
      );
      lines.push(`               key ${ring.elKey}`);
    }
    const l = r.ledger;
    lines.push(
      `  ledger  unprobeable=${l.unprobeable}  unsettled=${l.statesUnsettled.length}  ` +
        `skipped=${l.statesSkipped.length}  timersDeferred=${l.timersDeferred}`,
    );
    if (r.docOverflow > 0)
      lines.push(`  docOverflow  ${r.docOverflow}px wider than the viewport`);
  }

  if (quarantined?.length) {
    lines.push('  known (quarantined)');
    for (const q of quarantined)
      lines.push(`    ${q.kind}  ${q.state}  ${q.findingKey}  (${q.issue})`);
  }
  return lines.join('\n');
}

// 1024x768: a dialog whose panels reach the viewport edge only between the tablet and desktop navs.
const KNOWN_VIEWPORTS = new Set(
  [...AUDIT_VIEWPORTS, { width: 1024, height: 768 }].map(
    (v) => `${v.width}x${v.height}`,
  ),
);
const KNOWN_KINDS = new Set<string>([
  'collision',
  'escape',
  'ring',
  'spill',
  'overflow',
  'derailed',
]);

/** Reads and validates layout-known-findings.json; a bad row throws with its index and field. */
export function loadKnownFindings(): KnownFinding[] {
  const rows: unknown = knownFindingsData;
  if (!Array.isArray(rows))
    throw new Error('layout-known-findings.json must be a JSON array');

  return rows.map((raw, i) => {
    const r = raw as Record<string, unknown>;
    const str = (field: string): string => {
      const v = r[field];
      if (typeof v !== 'string' || v.trim() === '') {
        throw new Error(
          `layout-known-findings.json[${i}]: \`${field}\` must be a non-empty string`,
        );
      }
      return v;
    };
    if (typeof r.note !== 'string') {
      throw new Error(
        `layout-known-findings.json[${i}]: \`note\` must be a string`,
      );
    }
    if (r.intermittent !== undefined && typeof r.intermittent !== 'boolean') {
      throw new Error(
        `layout-known-findings.json[${i}]: \`intermittent\` must be a boolean`,
      );
    }
    const viewport = str('viewport');
    if (!KNOWN_VIEWPORTS.has(viewport)) {
      throw new Error(
        `layout-known-findings.json[${i}]: unknown \`viewport\` "${viewport}"`,
      );
    }
    const kind = str('kind');
    if (!KNOWN_KINDS.has(kind)) {
      throw new Error(
        `layout-known-findings.json[${i}]: unknown \`kind\` "${kind}"`,
      );
    }
    return {
      route: str('route'),
      viewport,
      state: str('state'),
      kind: kind as KnownFinding['kind'],
      findingKey: str('findingKey'),
      owner: str('owner'),
      issue: str('issue'),
      note: r.note,
      added: str('added'),
      intermittent: r.intermittent as boolean | undefined,
    };
  });
}

export interface FreshFinding {
  viewport: string;
  state: string;
  kind: string;
  findingKey: string;
  text: string;
}

/**
 * Splits a route's findings (`route` is the AuditRoute name): `fresh` gates, `matched` is quarantined, and `stale` (a quarantined
 * key that no longer fires) gates too so the file cannot quietly grow. Matching is exact.
 */
export function partitionFindings(
  reports: LayoutReport[],
  route: string,
  known: KnownFinding[] = loadKnownFindings(),
): { fresh: FreshFinding[]; matched: KnownFinding[]; stale: KnownFinding[] } {
  const scoped = known.filter((k) => k.route === route);

  const observed: FreshFinding[] = [];
  for (const r of reports) {
    const viewport = `${r.viewport.width}x${r.viewport.height}`;
    for (const state of r.findings) {
      for (const c of state.collisions) {
        observed.push({
          viewport,
          state: state.state,
          kind: 'collision',
          findingKey: `${c.keyA} ${c.keyB}`,
          text: `${c.area}px² ${c.a} over ${c.b}`,
        });
      }
      for (const e of state.escapes) {
        observed.push({
          viewport,
          state: state.state,
          kind: 'escape',
          findingKey: e.elKey,
          text: `${e.el} escapes ${e.clip} at ${fmtRect(e.escaped)} (via ${e.via})`,
        });
      }
      for (const s of state.spills ?? []) {
        observed.push({
          viewport,
          state: state.state,
          kind: 'spill',
          findingKey: s.elKey,
          text: `${s.el} paints ${s.sides} past ${s.container}`,
        });
      }
    }
    for (const x of r.extra ?? []) {
      observed.push({ viewport, ...x });
    }
    for (const ring of r.rings ?? []) {
      observed.push({
        viewport,
        state: ring.state,
        kind: 'ring',
        findingKey: ring.elKey,
        text: `${ring.el} ${ring.state} paint cut ${ring.sides} by ${ring.clip}`,
      });
    }
  }

  const id = (k: {
    viewport: string;
    state: string;
    kind: string;
    findingKey: string;
  }) => `${k.viewport} ${k.state} ${k.kind} ${k.findingKey}`;
  const seen = new Set(observed.map(id));
  const quarantined = new Set(scoped.map(id));

  return {
    fresh: observed.filter((o) => !quarantined.has(id(o))),
    matched: scoped.filter((k) => seen.has(id(k))),
    stale: scoped.filter((k) => !seen.has(id(k)) && k.intermittent !== true),
  };
}

// ---------------------------------------------------------------------------------------------
// auditLayout: one entry point for every rule at every state.

export type AuditState = 'scroll' | WalkKind;

/** Every state kind: the scroll walk, then tabs, disclosures, dialogs and menus. */
export const AUDIT_STATES: AuditState[] = [
  'scroll',
  'tab',
  'collapse',
  'dialog',
  'menu',
];

/** POSTs that only read: settings panels check permissions on mount, and the auto-assign modal previews on open. */
const READ_ONLY_POSTS: Array<(path: string, body: unknown) => boolean> = [
  (path) => /\/permission-checks\/$/.test(path),
  (path, body) =>
    path.endsWith('/steam/auto-assign/') &&
    (body as { preview?: unknown } | null)?.preview === true,
];

/** Triggers the route walk leaves alone: the navbar is walked once, on `/`. */
export const NAV_WALK_EXCLUDE = '[data-testid=nav-root]';

/** What each state may open in turn; overlays never open overlays. */
const NESTED: Record<WalkKind | 'base', WalkKind[]> = {
  base: ['tab', 'collapse', 'dialog', 'menu'],
  tab: ['collapse', 'dialog', 'menu'],
  dialog: ['tab', 'collapse'],
  collapse: [],
  menu: [],
};

export type WalkOutcome =
  | 'measured'
  | 'skipped'
  | 'derailed'
  | 'unactivated'
  | 'stuck'
  | 'empty';

export interface WalkRecord {
  viewport: string;
  state: string;
  outcome: WalkOutcome;
  detail?: string;
}

export interface AuditOptions {
  /** Quarantine scope: the route pattern, or `<area>:<name>` for an area spec. */
  label: string;
  /** Subtree to measure; default <body>. Must match exactly one element. */
  root?: string;
  viewports?: Viewport[];
  states?: AuditState[];
  /** Extra subtrees skipped by every rule and by the walk. */
  exclude?: string;
  /** Triggers inside these are not walked (still measured). Default: the navbar. */
  walkExclude?: string;
  /** React Router pattern the page may move within while walking; default: the start path. */
  routePattern?: string;
  /** Wall-clock budget for the whole audit; states past it are recorded as skipped. */
  budgetMs?: number;
  known?: KnownFinding[];
}

export interface LayoutAudit {
  label: string;
  reports: LayoutReport[];
  walk: WalkRecord[];
  fresh: FreshFinding[];
  matched: KnownFinding[];
  stale: KnownFinding[];
  /** Unmeasured or untrustworthy states: unsettled, skipped, empty, stuck, writes. */
  blind: string[];
  /** Non-GET API requests sent while walking; the walk must never write. */
  writes: string[];
  elapsedMs: number;
  message: string;
}

/** `/leagues/:leagueId/:tab?` -> a pathname matcher. */
export function routePatternRegExp(pattern: string): RegExp {
  const parts = pattern.split('/').filter(Boolean);
  let rx = '';
  for (const p of parts) {
    if (p === '*') rx += '(?:/.*)?';
    else if (p.startsWith(':') && p.endsWith('?')) rx += '(?:/[^/]+)?';
    else if (p.startsWith(':')) rx += '/[^/]+';
    else rx += `/${p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`;
  }
  return new RegExp(`^${rx || '/'}/?$`);
}

const findingId = (kind: string, key: string): string => `${kind} ${key}`;

function emptyReport(vp: Viewport): LayoutReport {
  const r = ringOnlyReport(vp, []);
  r.extra = [];
  return r;
}

interface MeasureResult {
  candidates: number;
  busy: boolean;
}

interface WalkContext {
  page: Page;
  opts: AuditOptions;
  vpName: string;
  report: LayoutReport;
  walk: WalkRecord[];
  /** Findings already reported at this viewport; a walk state reports only what is new. */
  seen: Set<string>;
  /** Trigger identities claimed at this viewport, so each is walked once. */
  claimed: Set<string>;
  started: number;
  budgetMs: number;
  scroll: boolean;
  /** Every kind the caller asked for. */
  kinds: WalkKind[];
  /** Counter naming each opened overlay's `data-layout-layer`. */
  layers: number;
  exclude: string;
  walkExclude: string;
  startUrl: string;
  allowPath: (path: string) => boolean;
  hasNav: boolean;
  loads: InFlightLoads;
}

/** Resource types whose arrival changes what a state renders. */
const LOAD_TYPES = new Set(['fetch', 'xhr', 'image']);

/**
 * The page's in-flight data and image requests. A state is measured once these drain: busy
 * markers only cover loading UI that declares itself, and a page measured before its data
 * arrives reports the loading screen as clean, or shows no content at all.
 */
class InFlightLoads {
  private readonly pending = new Set<Request>();
  private changedAt = Date.now();

  constructor(private readonly page: Page) {}

  private readonly onStart = (req: Request): void => {
    if (!LOAD_TYPES.has(req.resourceType())) return;
    this.pending.add(req);
    this.changedAt = Date.now();
  };

  private readonly onEnd = (req: Request): void => {
    if (this.pending.delete(req)) this.changedAt = Date.now();
  };

  attach(): void {
    this.page.on('request', this.onStart);
    this.page.on('requestfinished', this.onEnd);
    this.page.on('requestfailed', this.onEnd);
  }

  /**
   * Resolves once nothing is in flight and nothing has started or finished for `quietMs`, so
   * requests a response triggers (avatars in a just-rendered list) are waited for too. Past
   * `capMs` it gives up and the probe's own busy check decides whether the state is measurable.
   */
  async drained(quietMs = 150, capMs = 20_000): Promise<boolean> {
    // Quiet counts from the call too: a resize or an opened overlay starts its loads a frame later.
    const calledAt = Date.now();
    return poll(
      async () =>
        this.pending.size === 0 &&
        Date.now() - Math.max(this.changedAt, calledAt) >= quietMs,
      capMs,
    );
  }
}

const loadTrackers = new WeakMap<Page, InFlightLoads>();

/**
 * Starts counting the page's in-flight loads; idempotent. Call before the first navigation so
 * the audit also waits for requests the page started before auditLayout ran.
 */
export function trackPageLoads(page: Page): InFlightLoads {
  let loads = loadTrackers.get(page);
  if (!loads) {
    loads = new InFlightLoads(page);
    loads.attach();
    loadTrackers.set(page, loads);
  }
  return loads;
}

const walkEval = (page: Page, cfg: WalkConfig): Promise<WalkResult> =>
  page.evaluate(layoutWalkMain, cfg);

async function measureState(
  ctx: WalkContext,
  prefix: string,
  root: string | null,
  quietMs: number,
): Promise<MeasureResult> {
  const { page, report, seen } = ctx;
  const isBase = prefix === '';
  await ctx.loads.drained();
  await ensurePaint(page);
  const probe: LayoutReport = await page.evaluate(layoutProbeMain, {
    ...DEFAULTS,
    root,
    exclude: ctx.exclude,
    statePrefix: prefix,
    states: ctx.scroll ? ['scroll'] : [],
    scrollFractions: isBase ? [0.25, 0.5, 0.75, 1] : [0.5, 1],
    budgetMs: 15_000,
    baseQuietMs: quietMs,
  } satisfies ProbeConfig);
  const rings = await sweepRingsAndSpills(page, {
    root,
    exclude: [RING_EXCLUDE, ctx.exclude].filter(Boolean).join(','),
    minSpillPx: DEFAULTS.minSpillPx,
  });

  const fresh = (kind: string, key: string): boolean => {
    const id = findingId(kind, key);
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  };
  for (const f of probe.findings) {
    const kept: StateFinding = {
      state: f.state,
      collisions: f.collisions.filter((c) =>
        fresh('collision', `${c.keyA} ${c.keyB}`),
      ),
      escapes: f.escapes.filter((e) => fresh('escape', e.elKey)),
      spills: f.spills.filter((s) => fresh('spill', s.elKey)),
    };
    if (kept.collisions.length + kept.escapes.length + kept.spills.length)
      report.findings.push(kept);
  }
  const ringState = (s: string): string => (isBase ? s : `${prefix}/${s}`);
  for (const c of rings.clips) {
    if (fresh(`ring:${c.state}`, c.elKey))
      report.rings!.push({
        ...c,
        state: ringState(c.state) as RingClip['state'],
      });
  }
  for (const s of rings.spills) {
    if (fresh('spill', s.elKey)) {
      report.extra!.push({
        state: ringState(s.state),
        kind: 'spill',
        findingKey: s.elKey,
        text: `${s.el} paints ${s.sides} past ${s.container} when ${s.state === 'focus' ? 'focused' : 'hovered'}`,
      });
    }
  }
  const baseName = prefix || 'base';
  if (probe.docOverflow > 0 && fresh('overflow', 'document')) {
    report.extra!.push({
      state: baseName,
      kind: 'overflow',
      findingKey: 'document',
      text: `the document is ${probe.docOverflow}px wider than the viewport`,
    });
  }

  report.states.push(...probe.states);
  const l = report.ledger;
  const p = probe.ledger;
  if (isBase) {
    l.candidates = p.candidates;
    l.escapeCandidates = p.escapeCandidates;
    l.spillCandidates = p.spillCandidates;
    l.navbarHeightPx = p.navbarHeightPx;
    report.docOverflow = probe.docOverflow;
  }
  l.scrollContainers += p.scrollContainers;
  l.scrollContainersProbed += p.scrollContainersProbed;
  l.statesExercised.push(...p.statesExercised);
  l.statesSkipped.push(...p.statesSkipped);
  l.statesUnsettled.push(...p.statesUnsettled);
  l.disconnectedAtRestore.push(...p.disconnectedAtRestore);
  l.geometricEscapes += p.geometricEscapes;
  l.unprobeable += p.unprobeable;
  l.timersDeferred = p.timersDeferred;
  if (p.budgetExceededMs !== null) l.budgetExceededMs = p.budgetExceededMs;

  const busy = p.statesUnsettled.includes(baseName);
  return { candidates: p.candidates + p.spillCandidates, busy };
}

function stateName(prefix: string, t: TriggerRef): string {
  return `${prefix ? `${prefix}>` : ''}${t.kind}:${t.id}`;
}

const sameTrigger = (a: TriggerRef, b: TriggerRef): boolean =>
  a.kind === b.kind && a.group === b.group && a.id === b.id;

async function findTrigger(
  ctx: WalkContext,
  scope: string | null,
  t: TriggerRef,
): Promise<TriggerRef | undefined> {
  const res = await walkEval(ctx.page, {
    mode: 'list',
    scope,
    exclude: ctx.walkExclude,
    kinds: [t.kind],
    includeOpen: true,
  });
  return res.triggers.find((x) => sameTrigger(x, t));
}

async function overlayCount(
  page: Page,
  overlay: 'dialog' | 'menu',
  mark?: string,
): Promise<number> {
  return (
    await walkEval(page, {
      mode: 'overlay',
      scope: null,
      exclude: '',
      kinds: [],
      overlay,
      mark,
    })
  ).overlays;
}

/** Pointer first, then a trusted Enter on the focused trigger. */
async function activate(
  ctx: WalkContext,
  scope: string | null,
  t: TriggerRef,
  done: () => Promise<boolean>,
): Promise<'ok' | 'missing' | 'inert'> {
  const cfg: WalkConfig = {
    mode: 'activate',
    scope,
    exclude: ctx.walkExclude,
    kinds: [t.kind],
    target: t,
  };
  const res = await walkEval(ctx.page, cfg);
  if (!res.found) return 'missing';
  if (await poll(done, 1_500)) return 'ok';
  if (!ctx.allowPath(new URL(ctx.page.url()).pathname)) return 'ok';
  await walkEval(ctx.page, { ...cfg, mode: 'focus' });
  await ctx.page.keyboard.press('Enter');
  return (await poll(done, 1_500)) ? 'ok' : 'inert';
}

async function poll(
  check: () => Promise<boolean>,
  ms: number,
): Promise<boolean> {
  const until = Date.now() + ms;
  for (;;) {
    if (await check()) return true;
    if (Date.now() > until) return false;
    await new Promise((r) => setTimeout(r, 50));
  }
}

async function recover(ctx: WalkContext): Promise<void> {
  await ctx.page.goto(ctx.startUrl);
  if (ctx.hasNav) await prepareLayoutProbe(ctx.page);
}

async function blurActive(page: Page): Promise<void> {
  await page.evaluate(() =>
    (document.activeElement as HTMLElement | null)?.blur?.(),
  );
}

const derailed = (ctx: WalkContext): boolean =>
  !ctx.allowPath(new URL(ctx.page.url()).pathname);

function recordDerail(ctx: WalkContext, state: string, t: TriggerRef): void {
  const path = new URL(ctx.page.url()).pathname;
  ctx.walk.push({
    viewport: ctx.vpName,
    state,
    outcome: 'derailed',
    detail: path,
  });
  ctx.report.extra!.push({
    state,
    kind: 'derailed',
    findingKey: `${t.kind}:${t.id}`,
    text: `activating ${t.kind} "${t.id}" left the route for ${path}`,
  });
}

function overBudget(ctx: WalkContext): boolean {
  return Date.now() - ctx.started > ctx.budgetMs;
}

async function measureWalkState(
  ctx: WalkContext,
  state: string,
  root: string | null,
): Promise<void> {
  const m = await measureState(ctx, state, root, 0);
  if (m.busy) {
    ctx.walk.push({
      viewport: ctx.vpName,
      state,
      outcome: 'measured',
      detail: 'unsettled',
    });
  } else if (m.candidates === 0) {
    ctx.walk.push({ viewport: ctx.vpName, state, outcome: 'empty' });
  } else {
    ctx.walk.push({ viewport: ctx.vpName, state, outcome: 'measured' });
  }
}

/**
 * Walks every unclaimed trigger in `scope`: tabs one tablist at a time (restoring the original
 * tab), then disclosures, dialogs and menus. Each state is measured with every rule, then may
 * open what NESTED allows.
 */
async function walkScope(
  ctx: WalkContext,
  scope: string | null,
  kinds: WalkKind[],
  prefix: string,
): Promise<void> {
  if (!kinds.length) return;
  const { page } = ctx;
  const listed = (
    await walkEval(page, {
      mode: 'list',
      scope,
      exclude: ctx.walkExclude,
      kinds,
    })
  ).triggers;
  const sig = (t: TriggerRef): string => `${t.kind}|${t.group}|${t.id}`;
  const mine = listed.filter((t) => !ctx.claimed.has(sig(t)) && !t.disabled);
  // Claimed up front, so a nested state does not walk a trigger this scope will reach itself.
  for (const t of mine) ctx.claimed.add(sig(t));
  const skip = (state: string): void => {
    ctx.walk.push({
      viewport: ctx.vpName,
      state,
      outcome: 'skipped',
      detail: 'over budget',
    });
  };

  const groups = new Map<string, TriggerRef[]>();
  for (const t of mine.filter((x) => x.kind === 'tab')) {
    groups.set(t.group, [...(groups.get(t.group) ?? []), t]);
  }
  for (const [group, tabs] of groups) {
    const original = listed.find(
      (t) => t.kind === 'tab' && t.group === group && t.active,
    );
    let moved = false;
    for (const t of tabs) {
      if (t.active) continue;
      const state = stateName(prefix, t);
      if (overBudget(ctx)) {
        skip(state);
        continue;
      }
      const r = await activate(
        ctx,
        scope,
        t,
        async () =>
          derailed(ctx) || !!(await findTrigger(ctx, scope, t))?.active,
      );
      if (derailed(ctx)) {
        recordDerail(ctx, state, t);
        await recover(ctx);
        moved = false;
        break;
      }
      if (r !== 'ok') {
        ctx.walk.push({
          viewport: ctx.vpName,
          state,
          outcome: 'unactivated',
          detail: r,
        });
        continue;
      }
      moved = true;
      await measureWalkState(ctx, state, scope);
      await walkScope(
        ctx,
        scope,
        NESTED.tab.filter((k) => kinds.includes(k)),
        state,
      );
    }
    if (moved && original) {
      await activate(
        ctx,
        scope,
        original,
        async () => !!(await findTrigger(ctx, scope, original))?.active,
      );
    }
  }

  for (const t of mine.filter((x) => x.kind !== 'tab')) {
    const state = stateName(prefix, t);
    if (overBudget(ctx)) {
      skip(state);
      continue;
    }
    if (t.kind === 'collapse') {
      const r = await activate(
        ctx,
        scope,
        t,
        async () =>
          derailed(ctx) || !!(await findTrigger(ctx, scope, t))?.active,
      );
      if (derailed(ctx)) {
        recordDerail(ctx, state, t);
        await recover(ctx);
        continue;
      }
      if (r !== 'ok') {
        ctx.walk.push({
          viewport: ctx.vpName,
          state,
          outcome: 'unactivated',
          detail: r,
        });
        continue;
      }
      await measureWalkState(ctx, state, scope);
      await activate(
        ctx,
        scope,
        t,
        async () => !(await findTrigger(ctx, scope, t))?.active,
      );
      await blurActive(page);
      continue;
    }

    const overlay = t.kind === 'dialog' ? 'dialog' : 'menu';
    const before = await overlayCount(page, overlay);
    const r = await activate(
      ctx,
      scope,
      t,
      async () => derailed(ctx) || (await overlayCount(page, overlay)) > before,
    );
    if (derailed(ctx)) {
      recordDerail(ctx, state, t);
      await recover(ctx);
      continue;
    }
    if (r !== 'ok') {
      ctx.walk.push({
        viewport: ctx.vpName,
        state,
        outcome: 'unactivated',
        detail: r,
      });
      continue;
    }
    ctx.layers += 1;
    const layer = String(ctx.layers);
    await overlayCount(page, overlay, layer);
    const root = `[data-layout-layer="${layer}"]`;
    await measureWalkState(ctx, state, root);
    if (t.kind === 'dialog') {
      await walkScope(
        ctx,
        root,
        NESTED.dialog.filter((k) => ctx.kinds.includes(k)),
        state,
      );
    }
    await page.keyboard.press('Escape');
    const closed = await poll(
      async () => (await overlayCount(page, overlay)) <= before,
      3_000,
    );
    await page.evaluate(
      (sel) =>
        document
          .querySelectorAll(sel)
          .forEach((el) => el.removeAttribute('data-layout-layer')),
      root,
    );
    if (!closed) {
      ctx.walk.push({
        viewport: ctx.vpName,
        state,
        outcome: 'stuck',
        detail: 'Escape did not close it',
      });
      await recover(ctx);
      continue;
    }
    await blurActive(page);
  }
}

/**
 * Measures `root` with every rule (collision, escape, spill, rings at rest/focus/hover, and no
 * horizontal document overflow) at every viewport and every state the walk reaches. Asserts the
 * root exists and every measured state saw content, then partitions against the quarantine.
 * Gate with expectLayoutClean.
 */
export async function auditLayout(
  page: Page,
  opts: AuditOptions,
): Promise<LayoutAudit> {
  const started = Date.now();
  const viewports = opts.viewports ?? AUDIT_VIEWPORTS;
  const states = opts.states ?? AUDIT_STATES;
  const kinds = states.filter((s): s is WalkKind => s !== 'scroll');
  const root = opts.root ?? null;
  if (root) {
    await page
      .locator(root)
      .first()
      .waitFor({ state: 'attached', timeout: 5_000 })
      .catch(() => {});
    const n = await page.locator(root).count();
    if (n !== 1)
      throw new Error(`auditLayout root ${root} matched ${n} elements, not 1`);
  }
  const startUrl = page.url();
  const startPath = new URL(startUrl).pathname;
  const rx = opts.routePattern ? routePatternRegExp(opts.routePattern) : null;
  const allowPath = (p: string): boolean => (rx ? rx.test(p) : p === startPath);
  const hasNav = (await page.getByTestId('nav-root').count()) > 0;

  const writes: string[] = [];
  const onRequest = (req: Request): void => {
    const m = req.method();
    if (m === 'GET' || m === 'HEAD' || m === 'OPTIONS') return;
    const u = new URL(req.url());
    if (!u.pathname.startsWith('/api/')) return;
    let body: unknown = null;
    try {
      body = req.postDataJSON();
    } catch {
      body = null;
    }
    if (READ_ONLY_POSTS.some((ok) => ok(u.pathname, body))) return;
    writes.push(`${m} ${u.pathname}`);
  };
  page.on('request', onRequest);
  const loads = trackPageLoads(page);

  const reports: LayoutReport[] = [];
  const walk: WalkRecord[] = [];
  const blind: string[] = [];
  try {
    let current = page.viewportSize();
    for (const vp of viewports) {
      const vpName = `${vp.width}x${vp.height}`;
      const resized =
        current?.width !== vp.width || current?.height !== vp.height;
      if (resized) await page.setViewportSize(vp);
      current = vp;
      const report = emptyReport(vp);
      const ctx: WalkContext = {
        page,
        opts,
        vpName,
        report,
        walk,
        seen: new Set(),
        claimed: new Set(),
        started,
        budgetMs: opts.budgetMs ?? 150_000,
        scroll: states.includes('scroll'),
        kinds,
        layers: 0,
        exclude: opts.exclude ?? '',
        walkExclude: [opts.walkExclude ?? NAV_WALK_EXCLUDE, opts.exclude]
          .filter(Boolean)
          .join(','),
        startUrl,
        allowPath,
        hasNav,
        loads,
      };
      const base = await measureState(ctx, '', root, resized ? 400 : 0);
      walk.push({
        viewport: vpName,
        state: 'base',
        outcome: base.candidates ? 'measured' : 'empty',
      });
      await walkScope(ctx, root, kinds, '');
      reports.push(report);
    }
  } finally {
    page.off('request', onRequest);
  }

  for (const r of reports) {
    const vp = `${r.viewport.width}x${r.viewport.height}`;
    if (r.ledger.statesUnsettled.length)
      blind.push(
        `${vp}: still loading when measured: ${r.ledger.statesUnsettled.join(', ')}`,
      );
    if (r.ledger.statesSkipped.length)
      blind.push(
        `${vp}: scroll states skipped over the probe budget: ${r.ledger.statesSkipped.join(', ')}`,
      );
  }
  for (const w of walk) {
    if (w.outcome === 'skipped')
      blind.push(`${w.viewport}: ${w.state} skipped (${w.detail})`);
    if (w.outcome === 'empty')
      blind.push(`${w.viewport}: ${w.state} measured no content`);
    if (w.outcome === 'stuck')
      blind.push(`${w.viewport}: ${w.state} stuck: ${w.detail}`);
    if (w.outcome === 'unactivated')
      blind.push(
        `${w.viewport}: ${w.state} could not be activated (${w.detail})`,
      );
  }
  if (writes.length)
    blind.push(`the walk sent writes: ${[...new Set(writes)].join(', ')}`);
  if (derailedAtEnd(page, allowPath))
    blind.push(
      `the audit ended off the route at ${new URL(page.url()).pathname}`,
    );

  const { fresh, matched, stale } = partitionFindings(
    reports,
    opts.label,
    opts.known,
  );
  const elapsedMs = Date.now() - started;
  const unusual = walk.filter((w) => w.outcome !== 'measured' || w.detail);
  const message = [
    `${opts.label}  (${Math.round(elapsedMs / 1000)}s, ${walk.length} states)`,
    formatReports(reports, matched),
    ...(unusual.length
      ? [
          'walk',
          ...unusual.map(
            (w) =>
              `  ${w.viewport} ${w.state}: ${w.outcome}${w.detail ? ` (${w.detail})` : ''}`,
          ),
        ]
      : []),
    ...(blind.length ? ['blind', ...blind.map((b) => `  ${b}`)] : []),
    ...(stale.length
      ? [
          'stale quarantine rows (delete from frontend/tests/playwright/layout-known-findings.json)',
          ...stale.map(
            (s) =>
              `  ${s.viewport} ${s.state} ${s.kind} ${s.findingKey}  (${s.issue}, ${s.owner})`,
          ),
        ]
      : []),
  ].join('\n');
  return {
    label: opts.label,
    reports,
    walk,
    fresh,
    matched,
    stale,
    blind,
    writes,
    elapsedMs,
    message,
  };
}

function derailedAtEnd(page: Page, allowPath: (p: string) => boolean): boolean {
  return !allowPath(new URL(page.url()).pathname);
}

/** The gate every layout spec ends with: no fresh findings, no stale rows, no blind states. */
export function expectLayoutClean(audit: LayoutAudit): void {
  expect(audit.stale, audit.message).toEqual([]);
  expect(audit.fresh, audit.message).toEqual([]);
  expect(audit.blind, audit.message).toEqual([]);
}

export async function attachLayoutAudit(
  testInfo: TestInfo,
  audit: LayoutAudit,
): Promise<void> {
  await testInfo.attach('layout-walk', {
    contentType: 'application/json',
    body: JSON.stringify(audit.walk, null, 2),
  });
  await testInfo.attach('layout-states', {
    contentType: 'application/json',
    body: JSON.stringify(
      audit.reports.map((r) => ({
        viewport: r.viewport,
        states: r.states,
        ledger: r.ledger,
      })),
      null,
      2,
    ),
  });
  const measured = audit.walk.filter((w) => w.outcome === 'measured').length;
  testInfo.annotations.push({
    type: 'layout',
    description:
      `${audit.label} ${Math.round(audit.elapsedMs / 1000)}s states=${audit.walk.length} ` +
      `measured=${measured} fresh=${audit.fresh.length} known=${audit.matched.length} blind=${audit.blind.length}`,
  });
}
