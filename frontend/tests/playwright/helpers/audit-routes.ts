import type { Browser, BrowserContext } from '@playwright/test';

import routeConfig from '../../../app/routes';
import { API_URL } from '../fixtures/base-url';
import { getEventsTestData } from '../fixtures/events';
import { getHeroDraftByKey } from '../fixtures/herodraft';
import { getTournamentByKey } from './tournament';

/**
 * Routes swept by the page-wide audits. `name` is the route pattern: stable across reseeds,
 * unlike `path`, which carries database ids.
 */
export type AuditRoute = { name: string; path: string };

interface RouteEntry {
  path?: string;
  index?: boolean;
  children?: RouteEntry[];
}

/** Every page pattern in app/routes.tsx, e.g. `/leagues/:leagueId/:tab?`, in config order. */
export function discoverRoutePatterns(
  entries: RouteEntry[] = routeConfig as RouteEntry[],
  parent = '',
): string[] {
  const out: string[] = [];
  for (const e of entries) {
    const joined = e.path ? `${parent}/${e.path}`.replace(/\/+/g, '/') : parent;
    const pattern = joined || '/';
    if (e.index || e.path) out.push(pattern);
    if (e.children) out.push(...discoverRoutePatterns(e.children, joined));
  }
  return [...new Set(out)];
}

/** Routes the layout audit does not visit, each with the reason. */
export const ROUTE_SKIPS: Record<string, string> = {
  '/logout': 'ends the session; its loader redirects to /',
  '/done': 'post-login loader redirect to /',
  '/profile': 'client redirect to /user/:pk, audited there',
  '/edit-profile': 'client redirect to /user/:pk?edit=true, audited there',
  '/blog':
    'placeholder page: a permanent loading skeleton, nothing laid out yet',
  '/activity':
    'Discord Activity entry; renders only inside the embedded SDK handshake',
};

/** The seeded records the param resolvers draw from; one per param type. */
export interface AuditSeed {
  eventPk: number;
  orgPk: number;
  leaguePk: number;
  tournamentPk: number;
  repeaterId: number;
  heroDraftPk: number;
  seasonId: number;
  /** The league that owns `seasonId`; the season route pairs them. */
  seasonLeaguePk: number;
  invitationId?: string;
}

type Resolver = (seed: AuditSeed) => string;

/**
 * One resolver per param. A key qualified by its preceding segment (`user/:pk`) wins over the
 * bare param, for params whose meaning depends on the route. An optional param or splat that
 * resolves to '' is dropped: the default tab, whose siblings the state walk visits.
 */
export const PARAM_RESOLVERS: Record<string, Resolver> = {
  ':eventId': (s) => String(s.eventPk),
  ':leagueId': (s) => String(s.leaguePk),
  ':organizationId': (s) => String(s.orgPk),
  ':repeaterId': (s) => String(s.repeaterId),
  ':invitationId': (s) => {
    if (!s.invitationId)
      throw new Error('Survey layout audit requires a respondent invitation');
    return s.invitationId;
  },
  'tournament/:pk': (s) => String(s.tournamentPk),
  // Seeded profile with a full match history.
  'user/:pk': () => '1003',
  'herodraft/:id': (s) => String(s.heroDraftPk),
  'seasons/:seasonId': (s) => String(s.seasonId),
  ':tab?': () => '',
  '*': () => '',
};

/**
 * Whole-pattern overrides, consulted before PARAM_RESOLVERS: a param whose value must
 * match another param of the same route (a season belongs to one league).
 */
export const ROUTE_PARAM_OVERRIDES: Record<string, Record<string, Resolver>> = {
  '/leagues/:leagueId/seasons/:seasonId/:tab?': {
    ':leagueId': (s) => String(s.seasonLeaguePk),
  },
};

function patternOf(segments: string[]): string {
  return `/${segments.join('/')}`;
}

function resolverFor(segments: string[], i: number): Resolver | undefined {
  const seg = segments[i];
  const prev = segments[i - 1];
  return (
    ROUTE_PARAM_OVERRIDES[patternOf(segments)]?.[seg] ??
    (prev && !prev.startsWith(':')
      ? PARAM_RESOLVERS[`${prev}/${seg}`]
      : undefined) ??
    PARAM_RESOLVERS[seg]
  );
}

const isParam = (seg: string): boolean => seg.startsWith(':') || seg === '*';

/** Params of a pattern that have no resolver. */
export function unresolvedParams(pattern: string): string[] {
  const segs = pattern.split('/').filter(Boolean);
  return segs.filter((seg, i) => isParam(seg) && !resolverFor(segs, i));
}

export function resolveRoutePath(pattern: string, seed: AuditSeed): string {
  const segs = pattern.split('/').filter(Boolean);
  const parts = segs.map((seg, i) => {
    if (!isParam(seg)) return seg;
    const r = resolverFor(segs, i);
    if (!r) throw new Error(`${pattern}: no resolver for ${seg}`);
    return r(seed);
  });
  return `/${parts.filter(Boolean).join('/')}`;
}

/** Discovered patterns minus the skip list: one layout test each, generated at collection. */
export function discoverAuditRoutes(): string[] {
  return discoverRoutePatterns().filter((p) => !(p in ROUTE_SKIPS));
}

async function leaguePkByName(
  ctx: BrowserContext,
  name: string,
): Promise<number> {
  const res = await ctx.request.get(`${API_URL}/leagues/`);
  const row = ((await res.json()) as Array<{ pk: number; name: string }>).find(
    (l) => l.name === name,
  );
  if (!row)
    throw new Error(
      `League '${name}' not found. Run \`just db::populate::all\`.`,
    );
  return row.pk;
}

export async function resolveAuditSeed(browser: Browser): Promise<AuditSeed> {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const tournament = await getTournamentByKey(ctx, 'completed_bracket');
    if (!tournament) {
      throw new Error(
        "Tournament 'completed_bracket' not found. Run `just db::populate::all`.",
      );
    }
    const events = await getEventsTestData(ctx);
    // No fixture exposes a repeater id, and "Weekly Inhouse" has no pinned pk.
    const repResp = await ctx.request.get(
      `${API_URL}/events/repeaters/?organization=${events.orgPk}`,
    );
    const series = (
      (await repResp.json()) as Array<{ id: number; name: string }>
    ).find((r) => r.name === 'Weekly Inhouse');
    if (!series) {
      throw new Error(
        "Repeater 'Weekly Inhouse' not found. Run `just db::populate::all`.",
      );
    }
    const seasonLeaguePk = await leaguePkByName(
      ctx,
      'Season Fixture League Regular',
    );
    const seasonsResp = await ctx.request.get(
      `${API_URL}/leagues/${seasonLeaguePk}/seasons/`,
    );
    const season = (
      (await seasonsResp.json()) as {
        results: Array<{ pk: number; name: string }>;
      }
    ).results.find((s) => s.name === 'Season Fixture Regular');
    if (!season) {
      throw new Error(
        "Season 'Season Fixture Regular' not found. Run `just db::populate::all`.",
      );
    }
    const draft = await getHeroDraftByKey(ctx, 'two_captain_test');
    if (!draft) {
      throw new Error(
        "HeroDraft 'two_captain_test' not found. Run `just db::populate::all`.",
      );
    }
    return {
      eventPk: events.pk,
      orgPk: events.orgPk,
      leaguePk: await leaguePkByName(ctx, 'DTX League'),
      tournamentPk: tournament.pk,
      repeaterId: series.id,
      heroDraftPk: draft.pk,
      seasonId: season.pk,
      seasonLeaguePk,
    };
  } finally {
    await ctx.close();
  }
}

// The mobile overflow and hydration audits still sweep this fixed list.
export const AUDIT_ROUTE_COUNT = 13;

export async function resolveAuditRoutes(
  browser: Browser,
): Promise<AuditRoute[]> {
  const seed = await resolveAuditSeed(browser);
  const routes: AuditRoute[] = [
    { name: '/', path: '/' },
    { name: '/events', path: '/events' },
    { name: '/events/:eventId', path: `/events/${seed.eventPk}` },
    { name: '/tournaments', path: '/tournaments' },
    {
      name: '/tournament/:pk/players',
      path: `/tournament/${seed.tournamentPk}/players`,
    },
    {
      name: '/organizations/:organizationId',
      path: `/organizations/${seed.orgPk}`,
    },
    { name: '/leagues', path: '/leagues' },
    { name: '/user/:pk', path: '/user/1003' },
    { name: '/leagues/:leagueId', path: '/leagues/1' },
    {
      name: '/tournament/:pk/bracket',
      path: `/tournament/${seed.tournamentPk}/bracket`,
    },
    {
      name: '/events/:eventId/discord',
      path: `/events/${seed.eventPk}/discord`,
    },
    {
      name: '/event-series/:repeaterId',
      path: `/event-series/${seed.repeaterId}`,
    },
    { name: '/changelog', path: '/changelog' },
  ];
  if (routes.length !== AUDIT_ROUTE_COUNT) {
    throw new Error(
      `AUDIT_ROUTE_COUNT is ${AUDIT_ROUTE_COUNT} but ${routes.length} routes resolved`,
    );
  }
  return routes;
}
