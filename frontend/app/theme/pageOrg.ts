import type { QueryClient } from '@tanstack/react-query';
import { matchPath } from 'react-router';

import { useActivityViewStore } from '~/store/activityViewStore';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import { useLeagueStore } from '~/store/leagueStore';
import { useUserStore } from '~/store/userStore';

export type PageKind =
  | 'organization'
  | 'league'
  | 'event'
  | 'tournament'
  | 'herodraft'
  | 'series'
  | 'activity'
  | 'other';

export interface PageRef {
  /** `${kind}:${entityId}` */
  key: string;
  kind: PageKind;
  entityId: number | null;
}

export type PageOrg =
  | { status: 'none' | 'pending'; orgId: null }
  | { status: 'known'; orgId: number };

const NONE: PageOrg = { status: 'none', orgId: null };
const PENDING: PageOrg = { status: 'pending', orgId: null };

const ENTITY_ROUTES: readonly [pattern: string, kind: PageKind][] = [
  ['/organizations/:id', 'organization'],
  ['/leagues/:id/:tab?', 'league'],
  ['/events/:id/:tab?', 'event'],
  ['/rollcall/:id', 'event'],
  ['/tournament/:id/*', 'tournament'],
  ['/herodraft/:id', 'herodraft'],
  ['/event-series/:id', 'series'],
];

const pageRef = (kind: PageKind, entityId: number | null): PageRef => ({
  key: `${kind}:${entityId}`,
  kind,
  entityId,
});

/** Takes the router's committed pathname. On Back, `window.location` already names the next page. */
export function pageRefFor(pathname: string): PageRef {
  for (const [pattern, kind] of ENTITY_ROUTES) {
    const id = matchPath(pattern, pathname)?.params.id;
    if (id === undefined) continue;
    const pk = parseInt(id, 10);
    return pageRef(kind, Number.isNaN(pk) ? null : pk);
  }
  return pageRef(matchPath('/activity', pathname) ? 'activity' : 'other', null);
}

type OrgField = number | { pk?: number | null } | null | undefined;

const ORG_FIELDS: Record<PageKind, readonly string[]> = {
  organization: [],
  league: ['organization', 'organization_id'],
  event: ['organization'],
  tournament: ['organization_pk'],
  herodraft: ['organization_pk'],
  series: ['organization'],
  activity: ['organization_pk'],
  other: [],
};

/** The entity's organization, `null` when it has none, `undefined` when it does not say. */
function orgOf(entity: unknown, kind: PageKind): number | null | undefined {
  if (typeof entity !== 'object' || entity === null) return undefined;
  const record = entity as Record<string, OrgField>;
  let org: number | null | undefined;
  for (const field of ['org_pk', ...ORG_FIELDS[kind]]) {
    const value = record[field];
    const pk = typeof value === 'object' ? value?.pk : value;
    if (typeof pk === 'number') return pk;
    if (value !== undefined) org = null;
  }
  return org;
}

function activityEntities(): unknown[] {
  const { view } = useActivityViewStore.getState();
  const { draft } = useHeroDraftStore.getState();
  const { tournament } = useUserStore.getState();
  if (view?.kind === 'hero')
    return [draft?.id === view.id ? draft : null, tournament];
  return [tournament, view ? null : draft];
}

const QUERY_KINDS: readonly PageKind[] = ['event', 'tournament', 'herodraft'];

function liveEntities(
  { kind, entityId }: PageRef,
  client: QueryClient,
): unknown[] {
  if (kind === 'activity') return activityEntities();
  if (kind === 'league') {
    const league = useLeagueStore.getState().currentLeague;
    return [league?.pk === entityId ? league : null];
  }
  if (!QUERY_KINDS.includes(kind)) return [];
  const queried = client.getQueryData([kind, entityId]);
  if (kind !== 'herodraft') return [queried];
  const { draft } = useHeroDraftStore.getState();
  return [queried, draft?.id === entityId ? draft : null];
}

/** A series has no query of its own, so an empty loader answer is its failed request. */
function requestFailed(
  { kind, entityId }: PageRef,
  loaderEntity: unknown,
  client: QueryClient,
): boolean {
  if (kind === 'series') return loaderEntity === null;
  return (
    QUERY_KINDS.includes(kind) &&
    client.getQueryState([kind, entityId])?.status === 'error'
  );
}

// The last answer for the page on screen, so a request that fails later does not lose it.
const lastKnown = new WeakMap<QueryClient, { key: string; org: PageOrg }>();

/**
 * `loaderEntity` is the entity in the route's loader data, in either shape:
 * `null` when the loader found nothing, `undefined` while it has not answered.
 */
export function resolvePageOrg(
  ref: PageRef,
  loaderEntity: unknown,
  client: QueryClient,
): PageOrg {
  // The server shares one client between requests, so nothing may be remembered there.
  const remembers = typeof window !== 'undefined';
  if (remembers && lastKnown.get(client)?.key !== ref.key)
    lastKnown.delete(client);

  if (ref.kind === 'organization')
    return ref.entityId === null
      ? NONE
      : { status: 'known', orgId: ref.entityId };
  if (ref.kind === 'other') return NONE;
  if (ref.kind !== 'activity' && ref.entityId === null) return NONE;

  const decided = (org: PageOrg): PageOrg => {
    if (remembers) lastKnown.set(client, { key: ref.key, org });
    return org;
  };
  for (const entity of [...liveEntities(ref, client), loaderEntity]) {
    const orgId = orgOf(entity, ref.kind);
    if (orgId !== undefined)
      return decided(orgId === null ? NONE : { status: 'known', orgId });
  }
  const last = lastKnown.get(client);
  if (last) return last.org;
  return requestFailed(ref, loaderEntity, client) ? decided(NONE) : PENDING;
}

export function subscribePageOrgSources(
  client: QueryClient,
  onChange: () => void,
): () => void {
  const unsubscribes = [
    client.getQueryCache().subscribe(({ type }) => {
      // The other events also fire while components render and change no data.
      if (type === 'updated' || type === 'removed') onChange();
    }),
    useLeagueStore.subscribe(onChange),
    useHeroDraftStore.subscribe(onChange),
    useUserStore.subscribe(onChange),
    useActivityViewStore.subscribe(onChange),
  ];
  return () => unsubscribes.forEach((unsubscribe) => unsubscribe());
}
