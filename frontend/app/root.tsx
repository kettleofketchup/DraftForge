import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useEffect, useLayoutEffect } from 'react';
import type { LoaderFunctionArgs } from 'react-router';
import {
  data,
  isRouteErrorResponse,
  Links,
  Meta,
  Outlet,
  Scripts,
  ScrollRestoration,
  useLoaderData,
  useLocation,
} from 'react-router';
import { useChangeLanguage } from 'remix-i18next/react';
import { ScrollArea } from '~/components/ui/scroll-area';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { SharedPopoverRenderer } from '~/components/ui/shared-popover-renderer';
import { Toaster } from '~/components/ui/sonner';
import { TooltipProvider } from '~/components/ui/tooltip';
import { bindSurveyQueryHygiene } from '~/features/surveys/queries';
import { activityEntryPath } from '~/lib/activity-entry';
import {
  notifyDisplayOrgRoute,
  setDisplayOrgQueryClient,
} from '~/lib/displayOrg';
import { getLogger } from '~/lib/logger';
import { Sentry } from '~/lib/sentry';
import { resolveSessionHint } from '~/lib/sessionHint';
import { themeHeadScript } from '~/theme/headScript';
import { ThemeController } from '~/theme/ThemeController';
import { useAppliedTheme } from '~/theme/useAppliedTheme';
import type { Route } from './+types/root';
import './app.css';
import ResponsiveAppBar from './components/navbar/navbar';
import { ActiveDraftBanner } from './components/teamdraft/ActiveDraftBanner';
import {
  FloatingDraftIndicator,
  FloatingDraftSpacer,
} from './components/teamdraft/FloatingDraftIndicator';
import { FriendIdBanner } from './components/user/FriendIdBanner';
import './i18n/types';
import './styles/themes';

const log = getLogger('root');

const THEME_HEAD_SCRIPT = themeHeadScript();

export const links: Route.LinksFunction = () => [
  {
    rel: 'icon',
    href: '/favicon.ico',
    sizes: '16x16 32x32 48x48 64x64 256x256',
  },
  { rel: 'icon', href: '/favicon.svg', type: 'image/svg+xml', sizes: 'any' },
  { rel: 'apple-touch-icon', href: '/apple-touch-icon.png', sizes: '180x180' },
  { rel: 'manifest', href: '/manifest.json' },
];

export async function loader({ request }: LoaderFunctionArgs) {
  // Dynamic import keeps server-only code (`remix-i18next/server`, cookie
  // wiring) out of the client bundle.
  const { resolveRequestLocale } = await import('~/i18n/i18n.server');
  const { locale, setCookie } = await resolveRequestLocale(request);
  const sessionHint = resolveSessionHint(
    request.headers.get('Cookie'),
    new URL(request.url).pathname,
  );
  if (!setCookie) return { locale, sessionHint };
  return data(
    { locale, sessionHint },
    { headers: { 'Set-Cookie': setCookie } },
  );
}

export const meta: Route.MetaFunction = () => [
  { title: 'Tournament Tracker' },
  { name: 'description', content: 'Track your tournament progress' },
];

// ✅ Dev-only scripts injected client-side only, never during SSR
export function DevScripts() {
  useEffect(() => {
    log.debug(
      'DevScripts loaded',
      import.meta.env,
      'process.env',
      process.env.NODE_ENV,
    );

    // Skip react-scan under automation; navigator.webdriver also covers raw browser.newContext()
    const isPlaywright =
      typeof window !== 'undefined' &&
      ('playwright' in window || navigator.webdriver === true);
    const disableReactScan = import.meta.env.VITE_DISABLE_REACT_SCAN === 'true';

    if (import.meta.env.DEV && !isPlaywright && !disableReactScan) {
      import('react-scan').then((module) => {
        module.scan({
          enabled: true,
          trackUnnecessaryRenders: true,
          showToolbar: true,
        });
      });
    }
  }, []);

  return null;
}

// Create a client outside component to avoid recreation on renders
// Exported so route loaders can seed the cache, avoiding double-fetches
// WARNING: Module-level singleton shared across all concurrent SSR requests.
// NEVER call setQueryData/prefetchQuery from a server-side loader().
// Safe today because SSR only renders loading skeletons — no data is cached server-side.
// If SSR scope expands to render real data, move to per-request factory.
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 30, // 30 seconds — refetch on window focus after this
      refetchOnWindowFocus: true,
      retry: 1,
    },
  },
});
setDisplayOrgQueryClient(queryClient);

export function Layout({ children }: { children: React.ReactNode }) {
  const loaderData = useLoaderData<typeof loader>();
  const { pathname, search } = useLocation();
  useLayoutEffect(notifyDisplayOrgRoute, [pathname]);
  useEffect(() => bindSurveyQueryHygiene(queryClient), []);
  const isActivity =
    pathname === '/activity' || activityEntryPath(pathname, search) !== null;
  const locale = loaderData?.locale ?? 'en';
  useChangeLanguage(locale);
  const { htmlProps, orgQuery } = useAppliedTheme(queryClient);

  return (
    <html
      lang={locale}
      className="dark"
      {...htmlProps}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_HEAD_SCRIPT }} />
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <Meta />
        <Links />
      </head>
      <body>
        <QueryClientProvider client={queryClient}>
          <ThemeController {...orgQuery} />
          <TooltipProvider delayDuration={300}>
            <SharedPopoverProvider>
              <div className="flex flex-col w-screen h-screen justify-between">
                {!isActivity && <ResponsiveAppBar />}
                {!isActivity && <ActiveDraftBanner />}
                {!isActivity && <FriendIdBanner />}
                {isActivity ? (
                  <main id="outlet_root" className="flex-grow h-0 min-h-0">
                    {children}
                  </main>
                ) : (
                  <ScrollArea id="outlet_root" className="flex-grow h-0">
                    {children}
                    <FloatingDraftSpacer />
                  </ScrollArea>
                )}
              </div>
              <Toaster richColors closeButton position="top-center" />
              {!isActivity && <FloatingDraftIndicator />}
              <SharedPopoverRenderer />
            </SharedPopoverProvider>
          </TooltipProvider>
        </QueryClientProvider>

        <ScrollRestoration />
        <Scripts />
        <DevScripts />
      </body>
    </html>
  );
}

export function HydrateFallback() {
  return (
    <div className="flex items-center justify-center min-h-[400px]">
      <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent" />
    </div>
  );
}

export default function App() {
  return <Outlet />;
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
  let message = 'Oops!';
  let details = 'An unexpected error occurred.';
  let stack: string | undefined;

  if (isRouteErrorResponse(error)) {
    message = error.status === 404 ? '404' : 'Error';
    details =
      error.status === 404
        ? 'The requested page could not be found.'
        : error.statusText || details;
    if (error.status >= 500) {
      Sentry.captureMessage(
        `Route error: ${error.status} ${error.statusText}`,
        'error',
      );
    }
  } else if (error && error instanceof Error) {
    Sentry.captureException(error);
    if (import.meta.env.DEV) {
      details = error.message;
      stack = error.stack;
    }
  }

  return (
    <main className="pt-16 p-4 container mx-auto">
      <h1>{message}</h1>
      <p>{details}</p>
      {stack && (
        <pre className="w-full p-4 overflow-x-auto">
          <code>{stack}</code>
        </pre>
      )}
    </main>
  );
}
