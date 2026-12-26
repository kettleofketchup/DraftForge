// @vitest-environment jsdom
import { QueryClient } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { HeroDraft } from '~/components/herodraft/types';
import type { LeagueType } from '~/components/league/schemas';
import type { TournamentType } from '~/index';
import { useActivityViewStore } from '~/store/activityViewStore';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import { useLeagueStore } from '~/store/leagueStore';
import { useUserStore } from '~/store/userStore';

import {
  pageRefFor,
  resolvePageOrg,
  subscribePageOrgSources,
} from '../pageOrg';

const NONE = { status: 'none', orgId: null };
const PENDING = { status: 'pending', orgId: null };
const known = (orgId: number) => ({ status: 'known', orgId });

const A = 11;
const B = 22;

let client: QueryClient;
const at = (pathname: string, loaderEntity: unknown = null) =>
  resolvePageOrg(pageRefFor(pathname), loaderEntity, client);
const fail = (key: unknown[]) =>
  client
    .fetchQuery({
      queryKey: key,
      queryFn: () => Promise.reject(new Error('nope')),
      staleTime: 0,
      retry: false,
    })
    .catch(() => undefined);
const setLeague = (league: object | null) =>
  useLeagueStore.setState({ currentLeague: league as LeagueType | null });
const setHeroDraft = (draft: object | null) =>
  useHeroDraftStore.setState({ draft: draft as HeroDraft | null });
const setTournament = (tournament: object | null) =>
  useUserStore.setState({ tournament: tournament as TournamentType });

const resetStores = () => {
  setLeague(null);
  setHeroDraft(null);
  setTournament(null);
  useActivityViewStore.setState({ view: null });
};

beforeEach(() => {
  client = new QueryClient();
  resetStores();
});
afterEach(() => {
  client.clear();
  resetStores();
});

describe('pageRefFor', () => {
  it.each([
    ['/organizations/4', 'organization', 4],
    ['/leagues/7', 'league', 7],
    ['/leagues/7/users', 'league', 7],
    ['/events/7', 'event', 7],
    ['/events/7/signups', 'event', 7],
    ['/rollcall/7', 'event', 7],
    ['/tournament/7', 'tournament', 7],
    ['/tournament/7/bracket/match/3', 'tournament', 7],
    ['/herodraft/7', 'herodraft', 7],
    ['/event-series/7', 'series', 7],
    ['/activity', 'activity', null],
    ['/', 'other', null],
    ['/organizations', 'other', null],
    ['/events', 'other', null],
    ['/tournaments', 'other', null],
  ])('%s is %s %s', (pathname, kind, entityId) => {
    expect(pageRefFor(pathname)).toEqual({
      key: `${kind}:${entityId}`,
      kind,
      entityId,
    });
  });

  it('has no entity for an id that is not a number', () => {
    expect(pageRefFor('/tournament/abc')).toEqual({
      key: 'tournament:null',
      kind: 'tournament',
      entityId: null,
    });
  });
});

describe('the loader entity decides until a live one exists', () => {
  it.each([
    ['league SSR', '/leagues/7', { pk: 7, org_pk: A, org_theme: null }],
    ['league API', '/leagues/7', { pk: 7, organization: { pk: A } }],
    ['league API id', '/leagues/7', { pk: 7, organization_id: A }],
    ['event SSR', '/events/7', { id: 7, org_pk: A, org_theme: null }],
    ['event API', '/events/7', { id: 7, organization: A }],
    ['roll call SSR', '/rollcall/7', { id: 7, org_pk: A, org_theme: null }],
    ['roll call API', '/rollcall/7', { id: 7, organization: A }],
    ['tournament SSR', '/tournament/7', { pk: 7, org_pk: A, org_theme: null }],
    ['tournament API', '/tournament/7', { pk: 7, organization_pk: A }],
    ['hero draft SSR', '/herodraft/7', { pk: 7, org_pk: A, org_theme: null }],
    ['series API', '/event-series/7', { id: 7, organization: A }],
  ])('%s', (_name, pathname, entity) => {
    expect(at(pathname, entity)).toEqual(known(A));
  });

  it.each([
    ['league SSR', '/leagues/7', { pk: 7, org_pk: null }],
    ['league API', '/leagues/7', { pk: 7, organization: null }],
    ['event SSR', '/events/7', { id: 7, org_pk: null }],
    ['tournament SSR', '/tournament/7', { pk: 7, org_pk: null }],
    ['tournament API', '/tournament/7', { pk: 7, organization_pk: null }],
    ['hero draft SSR', '/herodraft/7', { pk: 7, org_pk: null }],
    ['series API', '/event-series/7', { id: 7, organization: null }],
  ])('%s without an organization is none', (_name, pathname, entity) => {
    expect(at(pathname, entity)).toEqual(NONE);
  });
});

it('reads the organization page from the URL', () => {
  expect(at('/organizations/4')).toEqual(known(4));
  expect(at('/organizations/4', { pk: 4, org_pk: 4 })).toEqual(known(4));
  expect(at('/organizations/abc')).toEqual(NONE);
});

describe('live data wins over the loader', () => {
  it.each([
    ['/events/7/signups', ['event', 7], { id: 7, organization: B }],
    ['/rollcall/7', ['event', 7], { id: 7, organization: B }],
    ['/tournament/7', ['tournament', 7], { pk: 7, organization_pk: B }],
    ['/herodraft/7', ['herodraft', 7], { id: 7, organization_pk: B }],
  ])('%s reads %j', (pathname, key, data) => {
    client.setQueryData(key, data);
    expect(at(pathname)).toEqual(known(B));
    expect(at(pathname, { org_pk: null })).toEqual(known(B));
    expect(at(pathname, { org_pk: A })).toEqual(known(B));
  });

  it('drops the loader organization when the live entity has none', () => {
    client.setQueryData(['tournament', 7], { pk: 7, organization_pk: null });
    expect(at('/tournament/7', { org_pk: A })).toEqual(NONE);
  });

  it('skips a live entity that does not carry the field', () => {
    client.setQueryData(['tournament', 7], { pk: 7, name: 'partial' });
    expect(at('/tournament/7', { org_pk: A })).toEqual(known(A));
    expect(at('/tournament/7')).toEqual(known(A));
  });

  it('ignores the entity of another page', () => {
    client.setQueryData(['tournament', 8], { pk: 8, organization_pk: B });
    setLeague({ pk: 8, organization: { pk: B } });
    setHeroDraft({ id: 8, organization_pk: B });
    expect(at('/tournament/7')).toEqual(PENDING);
    expect(at('/leagues/7')).toEqual(PENDING);
    expect(at('/herodraft/7')).toEqual(PENDING);
  });

  it('follows a league moved in place', () => {
    const loaded = { pk: 7, organization: { pk: A } };
    setLeague(loaded);
    expect(at('/leagues/7', loaded)).toEqual(known(A));
    setLeague({ pk: 7, organization: { pk: B } });
    expect(at('/leagues/7', loaded)).toEqual(known(B));
  });

  it('falls back to the hero draft store with the same id', () => {
    setHeroDraft({ id: 7, organization_pk: A });
    expect(at('/herodraft/7')).toEqual(known(A));
    client.setQueryData(['herodraft', 7], { id: 7, organization_pk: B });
    expect(at('/herodraft/7')).toEqual(known(B));
  });
});

describe('pending and failed', () => {
  it.each([
    '/leagues/7',
    '/events/7',
    '/rollcall/7',
    '/tournament/7',
    '/herodraft/7',
    '/activity',
  ])('%s is pending on first load', (pathname) => {
    expect(at(pathname)).toEqual(PENDING);
  });

  it('a series is pending until its loader has answered', () => {
    expect(
      resolvePageOrg(pageRefFor('/event-series/7'), undefined, client),
    ).toEqual(PENDING);
    expect(at('/event-series/7', null)).toEqual(NONE);
  });

  it('null SSR data, then a successful query', () => {
    expect(at('/tournament/7')).toEqual(PENDING);
    client.setQueryData(['tournament', 7], { pk: 7, organization_pk: A });
    expect(at('/tournament/7')).toEqual(known(A));
  });

  it.each([
    ['/events/7', ['event', 7]],
    ['/rollcall/7', ['event', 7]],
    ['/tournament/7', ['tournament', 7]],
    ['/herodraft/7', ['herodraft', 7]],
  ])('%s is none once its own query failed', async (pathname, key) => {
    await fail(key);
    expect(at(pathname)).toEqual(NONE);
  });

  it('stays none while a failed query is polled again', async () => {
    await fail(['tournament', 7]);
    expect(at('/tournament/7')).toEqual(NONE);
    void client
      .fetchQuery({
        queryKey: ['tournament', 7],
        queryFn: () => new Promise(() => undefined),
        staleTime: 0,
      })
      .catch(() => undefined);
    expect(client.getQueryState(['tournament', 7])?.status).toBe('pending');
    expect(at('/tournament/7')).toEqual(NONE);
  });

  it('keeps the loader organization when the first query fails', async () => {
    await fail(['tournament', 7]);
    expect(at('/tournament/7', { org_pk: A })).toEqual(known(A));
  });
});

describe('the known organization is kept while the entity id stays', () => {
  it('through a failed refetch', async () => {
    client.setQueryData(['tournament', 7], { pk: 7, organization_pk: A });
    await fail(['tournament', 7]);
    expect(client.getQueryState(['tournament', 7])?.status).toBe('error');
    expect(at('/tournament/7')).toEqual(known(A));
  });

  it.each([
    ['/leagues/7', '/leagues/7/users', { pk: 7, organization: { pk: A } }],
    ['/events/7', '/events/7/signups', { id: 7, organization: A }],
  ])('through a tab loader that returned null: %s', (from, to, entity) => {
    expect(at(from, entity)).toEqual(known(A));
    expect(at(to, null)).toEqual(known(A));
  });

  it('is dropped by another page', () => {
    expect(at('/leagues/7', { org_pk: A })).toEqual(known(A));
    expect(at('/leagues/8')).toEqual(PENDING);
    expect(at('/leagues/7')).toEqual(PENDING);
    expect(at('/leagues/7', { org_pk: A })).toEqual(known(A));
    expect(at('/')).toEqual(NONE);
    expect(at('/leagues/7')).toEqual(PENDING);
  });

  it('is not shared between query clients', () => {
    expect(at('/leagues/7', { org_pk: A })).toEqual(known(A));
    client = new QueryClient();
    expect(at('/leagues/7')).toEqual(PENDING);
  });
});

describe('/activity', () => {
  it('follows the tournament it shows', () => {
    setTournament({ pk: 1, organization_pk: A });
    expect(at('/activity')).toEqual(known(A));
    useActivityViewStore.setState({ view: { kind: 'bracket' } });
    expect(at('/activity')).toEqual(known(A));
  });

  it('follows the hero draft it shows', () => {
    setTournament({ pk: 1, organization_pk: A });
    useActivityViewStore.setState({ view: { kind: 'hero', id: 7 } });
    expect(at('/activity')).toEqual(known(A));
    setHeroDraft({ id: 7, organization_pk: B });
    expect(at('/activity')).toEqual(known(B));
  });

  it('ignores a hero draft it does not show', () => {
    setTournament({ pk: 1, organization_pk: A });
    setHeroDraft({ id: 8, organization_pk: B });
    useActivityViewStore.setState({ view: { kind: 'hero', id: 7 } });
    expect(at('/activity')).toEqual(known(A));
  });

  it('is none when what it shows has no organization', () => {
    setTournament({ pk: 1, organization_pk: null });
    expect(at('/activity')).toEqual(NONE);
  });
});

it('a list filtered by organization has none', () => {
  window.history.pushState({}, '', '/events?organization=5');
  expect(at('/events')).toEqual(NONE);
  window.history.pushState({}, '', '/');
});

it('uses the committed page, not the address bar', () => {
  window.history.pushState({}, '', '/organizations/9');
  expect(at('/organizations/4')).toEqual(known(4));
  window.history.pushState({}, '', '/');
});

describe('subscribePageOrgSources', () => {
  it('is silent when a component mounts a query, which happens while it renders', () => {
    const onChange = vi.fn();
    const unsubscribe = subscribePageOrgSources(client, onChange);
    client.getQueryCache().build(client, { queryKey: ['event', 7] });
    expect(onChange).not.toHaveBeenCalled();
    unsubscribe();
  });

  it('reports every source and stops when unsubscribed', async () => {
    const onChange = vi.fn();
    const unsubscribe = subscribePageOrgSources(client, onChange);
    const changes = [
      () => client.setQueryData(['event', 7], { organization: A }),
      () => setLeague({ pk: 7 }),
      () => setHeroDraft({ id: 7 }),
      () => setTournament({ pk: 7 }),
      () => useActivityViewStore.setState({ view: { kind: 'bracket' } }),
    ];
    for (const change of changes) {
      onChange.mockClear();
      change();
      await vi.waitFor(() => expect(onChange).toHaveBeenCalled());
    }
    unsubscribe();
    onChange.mockClear();
    changes.forEach((change) => change());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(onChange).not.toHaveBeenCalled();
  });
});
