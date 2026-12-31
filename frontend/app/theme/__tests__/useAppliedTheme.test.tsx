// @vitest-environment jsdom
import { act, render } from '@testing-library/react';
import { renderToString } from 'react-dom/server';
import { createRoutesStub } from 'react-router';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { ErrorBoundary, Layout } from '~/root';

import { setViewerTheme } from '../cookies';
import { themeHeadScript } from '../headScript';
import { notifyThemeInputs } from '../inputs';
import { DEFAULT_THEME_ID } from '../registry';
import { useAppliedTheme } from '../useAppliedTheme';
import { VIEWER_ID } from './firstPaintCases';

let renders = 0;

function Probe() {
  renders += 1;
  const { resolved, htmlProps } = useAppliedTheme();
  return (
    <div data-testid="probe" data-source={resolved.source} {...htmlProps} />
  );
}

beforeEach(() => {
  renders = 0;
  setViewerTheme(null);
});
afterEach(() => setViewerTheme(null));

describe('useAppliedTheme', () => {
  it('follows the viewer theme', () => {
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
    });
    expect(renders).toBe(before);
  });

  it('renders the default on the server, whatever the cookie', () => {
    setViewerTheme(VIEWER_ID);
    expect(renderToString(<Probe />)).toContain(
      `data-theme="${DEFAULT_THEME_ID}"`,
    );
  });
});

describe('root Layout', () => {
  // /activity renders Layout without the navbar and its data.
  function serverHtml(Component: () => React.ReactNode): string {
    const App = createRoutesStub([{ path: '/activity', Component }]);
    return renderToString(<App initialEntries={['/activity']} />);
  }

  // React moves <meta> and preload links ahead of it; neither waits for the network.
  it('runs the theme script in <head>, before any other script or stylesheet', () => {
    const html = serverHtml(() => <Layout>page</Layout>);
    expect(html).toContain(`data-theme="${DEFAULT_THEME_ID}"`);
    const [head] = html.split('</head>');
    const script = `<script>${themeHeadScript()}</script>`;
    expect(head).toContain(script);
    expect(head.split(script)[0]).not.toMatch(/<script|stylesheet|<style/);
  });

  it('renders the default around the error page', () => {
    setViewerTheme(VIEWER_ID);
    const html = serverHtml(() => (
      <Layout>
        <ErrorBoundary error={new Error('boom')} params={{}} />
      </Layout>
    ));
    expect(html).toContain('Oops!');
    expect(html).toContain(`data-theme="${DEFAULT_THEME_ID}"`);
  });
});
