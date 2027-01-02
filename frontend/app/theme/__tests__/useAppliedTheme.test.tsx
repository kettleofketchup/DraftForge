// @vitest-environment jsdom
import { act, cleanup, render, waitFor } from '@testing-library/react';
import { renderToString } from 'react-dom/server';
import {
  createRoutesStub,
  Outlet,
  useNavigate,
  type NavigateFunction,
} from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import api from '~/components/api/axios';
import { orgThemeKey } from '~/features/org-theme/api';
import { ErrorBoundary, Layout, queryClient } from '~/root';
import { useUserStore } from '~/store/userStore';

import {
  setActivityOrgThemesAllowed,
  setOrgThemesAllowed,
  setViewerTheme,
} from '../cookies';
import { themeHeadScript } from '../headScript';
import {
  notifyThemeInputs,
  resetHeldTheme,
  setThemePreview,
  themePreview,
} from '../inputs';
import { buildOrgThemeVars } from '../orgTheme';
import { HOLD_MS } from '../pageOrgTheme';
import { DEFAULT_THEME_ID } from '../registry';
import type { OrgThemeConfig } from '../types';
import { useAppliedTheme } from '../useAppliedTheme';
import { VIEWER_ID } from './firstPaintCases';

vi.mock('~/components/navbar/navbar', () => ({ default: () => null }));
vi.mock('~/components/teamdraft/ActiveDraftBanner', () => ({
  ActiveDraftBanner: () => null,
}));
vi.mock('~/components/teamdraft/FloatingDraftIndicator', () => ({
  FloatingDraftIndicator: () => null,
  FloatingDraftSpacer: () => null,
}));
vi.mock('~/components/user/FriendIdBanner', () => ({
  FriendIdBanner: () => null,
}));

const theme = (
  base: OrgThemeConfig['base'],
  primary: string | null = null,
): OrgThemeConfig => ({
  base,
  primary,
  accent: null,
  background_tint: null,
  radius: null,
  heading_font: null,
});
const AEGIS = theme('aegis', '#0f766e');
const TIDAL = theme('tidal');
const A = 11;
const B = 22;

const get = vi.spyOn(api, 'get');
const themeCalls = () =>
  get.mock.calls.filter(([url]) => String(url).endsWith('/theme/'));

/** What the theme endpoint answers per organization; an organization left out hangs. */
let answers: Map<number, Promise<unknown>>;
const answer = (orgId: number, value: OrgThemeConfig | null) =>
  answers.set(
    orgId,
    Promise.resolve({ data: { organization_pk: orgId, theme: value } }),
  );
function answerLater(orgId: number) {
  let resolve!: (value: unknown) => void;
  answers.set(orgId, new Promise((r) => (resolve = r)));
  return (value: OrgThemeConfig | null) =>
    resolve({ data: { organization_pk: orgId, theme: value } });
}

const reset = () => {
  setViewerTheme(null);
  setOrgThemesAllowed(true);
  setActivityOrgThemesAllowed(true);
  setThemePreview(undefined);
  resetHeldTheme();
  queryClient.clear();
  useUserStore.setState({ tournament: null as never });
};

beforeEach(() => {
  reset();
  answers = new Map();
  get.mockReset();
  get.mockImplementation((url) => {
    const orgId = Number(/organizations\/(\d+)\/theme/.exec(String(url))?.[1]);
    return (answers.get(orgId) ??
      new Promise(() => undefined)) as Promise<never>;
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  reset();
});

let navigate: NavigateFunction;
function Page() {
  navigate = useNavigate();
  return <div>page</div>;
}

/** API entities, as the client loaders return them. */
const TOURNAMENTS: Record<string, object | null> = {
  1: { pk: 1, organization_pk: A },
  2: { pk: 2, organization_pk: B },
  3: { pk: 3, organization_pk: A },
  4: null,
};

const Shell = () => (
  <Layout>
    <Outlet />
  </Layout>
);

const App = createRoutesStub([
  {
    id: 'root',
    path: '/',
    Component: Shell,
    ErrorBoundary: ({ error, params }) => (
      <Layout>
        <ErrorBoundary error={error} params={params as object} />
      </Layout>
    ),
    children: [
      { path: 'activity', Component: Page },
      { path: 'tournaments', Component: Page },
      {
        path: 'broken',
        Component: () => {
          throw new Error('boom');
        },
      },
      {
        id: 'tournament',
        path: 'tournament/:pk/*',
        Component: Page,
        loader: ({ params }) => ({
          tournament: TOURNAMENTS[params.pk ?? ''] ?? null,
        }),
      },
    ],
  },
]);

/** The page as a full load has it, with this entity in the server's payload. */
const app = (path: string, tournament?: object | null) => (
  <App
    initialEntries={[path]}
    hydrationData={{
      loaderData: {
        root: null,
        tournament: { tournament: tournament ?? null },
      },
    }}
  />
);

const html = () => document.documentElement;
const shown = () => html().getAttribute('data-theme');

/** Every `data-theme` that `<html>` has had since the last call, first to last. */
let seen: string[];
let observer: MutationObserver;
function note(records: MutationRecord[]) {
  for (const { oldValue } of records) if (oldValue) seen.push(oldValue);
}
function startRecording() {
  seen = [];
  observer = new MutationObserver(note);
  observer.observe(html(), {
    attributeFilter: ['data-theme'],
    attributeOldValue: true,
  });
}
function recorded(): string[] {
  note(observer.takeRecords());
  observer.disconnect();
  return [...seen, shown() ?? ''].filter((id, i, all) => id !== all[i - 1]);
}

async function open(path: string, tournament?: object | null) {
  await act(async () => {
    render(app(path, tournament), { container: document });
  });
}
const go = (path: string) => act(async () => navigate(path));

describe('viewer theme', () => {
  let renders = 0;
  const Probe = createRoutesStub([
    {
      path: '/',
      Component: () => {
        renders += 1;
        const { resolved, htmlProps } = useAppliedTheme(queryClient);
        return (
          <div
            data-testid="probe"
            data-source={resolved.source}
            {...htmlProps}
          />
        );
      },
    },
  ]);

  it('is followed', () => {
    const { getByTestId } = render(<Probe />);
    const probe = getByTestId('probe');
    expect(probe).toHaveAttribute('data-theme', DEFAULT_THEME_ID);
    act(() => setViewerTheme(VIEWER_ID));
    expect(probe).toHaveAttribute('data-theme', VIEWER_ID);
    expect(probe).toHaveAttribute('data-source', 'viewer');
    expect(probe).not.toHaveAttribute('data-org-theme');
    expect(probe).not.toHaveAttribute('style');
  });

  it('does not render again when no input changed', () => {
    setViewerTheme(VIEWER_ID);
    render(<Probe />);
    const before = renders;
    act(() => {
      notifyThemeInputs();
      setViewerTheme(VIEWER_ID);
      queryClient.setQueryData(['unrelated'], 1);
    });
    expect(renders).toBe(before);
  });

  it('is not read on the server', () => {
    setViewerTheme(VIEWER_ID);
    expect(renderToString(<Probe />)).toContain(
      `data-theme="${DEFAULT_THEME_ID}"`,
    );
  });
});

describe('server render', () => {
  const htmlTag = (page: string) => /<html[^>]*>/.exec(page)?.[0] ?? '';

  // React moves <meta> and preload links ahead of it; neither waits for the network.
  it('runs the theme script in <head>, before any other script or stylesheet', () => {
    const page = renderToString(app('/tournaments'));
    expect(htmlTag(page)).toContain(`data-theme="${DEFAULT_THEME_ID}"`);
    const [head] = page.split('</head>');
    const script = `<script>${themeHeadScript()}</script>`;
    expect(head).toContain(script);
    expect(head.split(script)[0]).not.toMatch(/<script|stylesheet|<style/);
  });

  it('renders the default around the error page', () => {
    setViewerTheme(VIEWER_ID);
    const Failed = createRoutesStub([
      {
        path: '/tournaments',
        Component: () => (
          <Layout>
            <ErrorBoundary error={new Error('boom')} params={{}} />
          </Layout>
        ),
      },
    ]);
    const page = renderToString(<Failed initialEntries={['/tournaments']} />);
    expect(page).toContain('Oops!');
    expect(htmlTag(page)).toContain(`data-theme="${DEFAULT_THEME_ID}"`);
  });

  it('carries the organization theme, whatever this browser chose', () => {
    const entity = { pk: 1, org_pk: A, org_theme: AEGIS };
    const page = renderToString(app('/tournament/1', entity));
    const tag = htmlTag(page);
    expect(tag).toContain('data-theme="aegis"');
    expect(tag).toContain('data-org-theme');
    expect(tag).toContain(
      `--primary-fill:${buildOrgThemeVars(AEGIS)['--primary-fill']}`,
    );
    setViewerTheme(VIEWER_ID);
    setOrgThemesAllowed(false);
    expect(htmlTag(renderToString(app('/tournament/1', entity)))).toBe(tag);
  });

  it('leaves the query client that all requests share alone', () => {
    renderToString(
      app('/tournament/1', { pk: 1, org_pk: A, org_theme: AEGIS }),
    );
    expect(
      queryClient
        .getQueryCache()
        .getAll()
        .filter(({ queryKey }) => queryKey[0] === 'org-theme'),
    ).toEqual([]);
  });

  it('renders the default for a theme it cannot use', () => {
    const page = renderToString(
      app('/tournament/1', {
        pk: 1,
        org_pk: A,
        org_theme: { base: 'no-such-theme' },
      }),
    );
    expect(htmlTag(page)).toContain(`data-theme="${DEFAULT_THEME_ID}"`);
    expect(htmlTag(page)).not.toContain('data-org-theme');
  });
});

describe('theme in the server payload', () => {
  const entity = { pk: 1, org_pk: A, org_theme: AEGIS };

  it('is replaced by the current one after a single request', async () => {
    const respond = answerLater(A);
    await open('/tournament/1', entity);
    startRecording();
    expect(shown()).toBe('aegis');
    expect(queryClient.getQueryState(orgThemeKey(A))).toMatchObject({
      data: AEGIS,
      dataUpdatedAt: 0,
    });
    await act(async () => respond(TIDAL));
    await waitFor(() => expect(shown()).toBe('tidal'));
    expect(recorded()).toEqual(['aegis', 'tidal']);
    expect(themeCalls()).toHaveLength(1);
  });

  it('stays when the request fails', async () => {
    queryClient.setDefaultOptions({ queries: { retry: false } });
    const failure = Promise.reject(new Error('nope'));
    failure.catch(() => undefined);
    answers.set(A, failure);
    await open('/tournament/1', entity);
    startRecording();
    await waitFor(() =>
      expect(queryClient.getQueryState(orgThemeKey(A))?.status).toBe('error'),
    );
    expect(recorded()).toEqual(['aegis']);
    expect(html()).toHaveAttribute('data-org-theme');
  });

  it('null means no theme; a missing key keeps what is shown', async () => {
    await open('/tournament/1', { pk: 1, org_pk: A, org_theme: null });
    expect(shown()).toBe(DEFAULT_THEME_ID);
    expect(queryClient.getQueryData(orgThemeKey(A))).toBeNull();

    queryClient.setQueryData(orgThemeKey(A), AEGIS);
    await waitFor(() => expect(shown()).toBe('aegis'));
    startRecording();
    await go('/tournament/2');
    expect(recorded()).toEqual(['aegis']);
  });

  it('a theme it cannot use is not cached', async () => {
    await open('/tournament/1', {
      ...entity,
      org_theme: { base: 'no-such-theme' },
    });
    expect(shown()).toBe(DEFAULT_THEME_ID);
    expect(queryClient.getQueryData(orgThemeKey(A))).toBeUndefined();
    expect(themeCalls()).toHaveLength(1);
  });
});

describe('navigation', () => {
  beforeEach(() => {
    setViewerTheme('slate');
    queryClient.setQueryData(orgThemeKey(A), AEGIS);
  });

  it('applies a cached organization in the same commit as its page', async () => {
    queryClient.setQueryData(orgThemeKey(B), TIDAL);
    await open('/tournament/1', TOURNAMENTS[1]);
    startRecording();
    await go('/tournament/2');
    expect(recorded()).toEqual(['aegis', 'tidal']);
    startRecording();
    await go('/tournament/3');
    expect(recorded()).toEqual(['tidal', 'aegis']);
  });

  it('shows the viewer theme again on a page without an organization', async () => {
    await open('/tournament/1', TOURNAMENTS[1]);
    expect(html()).toHaveAttribute('style');
    startRecording();
    await go('/tournaments');
    expect(recorded()).toEqual(['aegis', 'slate']);
    expect(html()).not.toHaveAttribute('data-org-theme');
    expect(html().style.length).toBe(0);
  });

  it('keeps the current look while the next theme is slow', async () => {
    const respond = answerLater(B);
    await open('/tournament/1', TOURNAMENTS[1]);
    startRecording();
    await go('/tournament/2');
    expect(shown()).toBe('aegis');
    await act(async () => respond(TIDAL));
    await waitFor(() => expect(shown()).toBe('tidal'));
    expect(recorded()).toEqual(['aegis', 'tidal']);
  });

  it('gives up the current look when the hold expires', async () => {
    await open('/tournament/1', TOURNAMENTS[1]);
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    startRecording();
    // The entity is missing too: pending, then known halfway through the hold.
    await go('/tournament/4');
    const wait = (ms: number) =>
      act(() => vi.advanceTimersByTimeAsync(ms).then(() => undefined));
    await wait(HOLD_MS - 100);
    queryClient.setQueryData(['tournament', 4], { pk: 4, organization_pk: B });
    await wait(50);
    expect(shown()).toBe('aegis');
    await wait(50);
    expect(shown()).toBe('slate');
    expect(recorded()).toEqual(['aegis', 'slate']);

    // Leaving the page forgets that it expired.
    await go('/tournament/1');
    startRecording();
    await go('/tournament/4');
    expect(recorded()).toEqual(['aegis']);
  });

  it('starts a new hold when a page changes organization in place', async () => {
    await open('/tournament/1', TOURNAMENTS[1]);
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const wait = (ms: number) =>
      act(() => vi.advanceTimersByTimeAsync(ms).then(() => undefined));
    startRecording();
    queryClient.setQueryData(['tournament', 1], { pk: 1, organization_pk: B });
    await wait(HOLD_MS - 100);
    expect(shown()).toBe('aegis');
    await wait(150);
    expect(shown()).toBe('slate');
    expect(recorded()).toEqual(['aegis', 'slate']);
  });

  it('shows the viewer theme on an error page reached from an organization', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    await open('/tournament/1', TOURNAMENTS[1]);
    await go('/broken');
    expect(document.body).toHaveTextContent('Oops!');
    expect(shown()).toBe('slate');
    expect(html()).not.toHaveAttribute('data-org-theme');
    vi.mocked(console.error).mockRestore();
  });
});

describe('choices', () => {
  beforeEach(() => {
    setViewerTheme('slate');
    queryClient.setQueryData(orgThemeKey(A), AEGIS);
  });

  it('the opt-out turns organization themes off and on', async () => {
    await open('/tournament/1', TOURNAMENTS[1]);
    act(() => setOrgThemesAllowed(false));
    expect(shown()).toBe('slate');
    expect(html().style.length).toBe(0);
    act(() => setOrgThemesAllowed(true));
    expect(shown()).toBe('aegis');
  });

  it('nothing is requested after the opt-out', async () => {
    queryClient.clear();
    setOrgThemesAllowed(false);
    await open('/tournament/1', TOURNAMENTS[1]);
    expect(themeCalls()).toEqual([]);
  });

  it('the Activity follows its own setting', async () => {
    useUserStore.setState({
      tournament: { pk: 1, organization_pk: A } as never,
    });
    setOrgThemesAllowed(false);
    await open('/activity');
    expect(shown()).toBe('aegis');
    act(() => setActivityOrgThemesAllowed(false));
    expect(shown()).toBe('slate');
  });

  it('a preview wins until the route changes', async () => {
    await open('/tournament/1', TOURNAMENTS[1]);
    act(() => setThemePreview({ theme: TIDAL }));
    expect(shown()).toBe('tidal');
    act(() => setThemePreview({ theme: null }));
    expect(shown()).toBe('slate');
    await go('/tournament/3');
    expect(shown()).toBe('aegis');
    expect(themePreview()).toBeUndefined();
  });
});
