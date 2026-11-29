import { reactRouter } from '@react-router/dev/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig, type Plugin } from 'vite';
import tsconfigPaths from 'vite-tsconfig-paths';

// Vitest files under app/ import things the dev server never serves (vitest,
// @testing-library, fixtures in backend/), so keep them out of its globs.
const NOT_TESTS = ['!**/__tests__/**', '!**/*.test.*'];

// nginx caches SSR HTML for 10 min (proxy_cache_valid). Dev-server HTML embeds
// this server instance's React Router manifest version, so after a frontend
// restart the cached page fails every /__manifest check and reloads in a loop.
// Vite sets its own Cache-Control on modules and deps, so this only lands on
// documents and other app responses.
function noStoreDevResponses(): Plugin {
  return {
    name: 'draftforge:no-store-dev-responses',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use((_req, res, next) => {
        res.setHeader('Cache-Control', 'no-store');
        next();
      });
    },
  };
}

// Note: `reactRouter()` no longer accepts a babel option in current versions;
// React Compiler integration (babel-plugin-react-compiler) must be configured
// via the React Router config file (react-router.config.ts) or a dedicated
// babel plugin if reintroduced.

export default defineConfig({
  plugins: [
    noStoreDevResponses(),
    tailwindcss(),
    reactRouter(),
    tsconfigPaths(),
  ],
  build: {
    rollupOptions: {
      // Fewer, larger chunks; without this a cold load is ~60 requests, many single icons.
      output: {
        experimentalMinChunkSize: 20_000,
        manualChunks(id) {
          if (id.includes('/node_modules/lucide-react/')) return 'icons';
        },
      },
      onwarn(warning, warn) {
        // Suppress sourcemap warnings from "use client" directive transformation
        // These occur because React Router's Vite plugin transforms the directive
        // and loses sourcemap info. Verified harmless - no underlying errors hidden.
        if (warning.code === 'SOURCEMAP_ERROR') return;
        warn(warning);
      },
    },
  },
  server: {
    allowedHosts: [
      'localhost',
      'dota.kettle.sh',
      'nginx',
      ...(process.env.VITE_EXTRA_ALLOWED_HOSTS ?? '')
        .split(',')
        .map((h) => h.trim())
        .filter(Boolean),
    ],
    // Don't watch Playwright artifact directories — they churn during
    // test runs (HTML reports, traces, screenshots, videos) and Vite's
    // file watcher fires HMR page-reloads on every write, invalidating
    // the transform cache mid-flight. Long suite runs orphan dozens of
    // module-transform requests this way and surface as random "page
    // stuck on loader spinner" flakes (GH issue #214). Adding to both
    // the chokidar-level `watch.ignored` and HMR's logical exclusion
    // list belt-and-suspenders.
    watch: {
      ignored: [
        '**/playwright-report/**',
        '**/test-results/**',
        '**/.playwright/**',
      ],
      // Chokidar drops a second `change` for a file within 50ms of the first
      // (no trailing emit), so an edit and a quick revert or `git checkout`
      // leaves the first edit's transform cached until the next change.
      // Waiting for the file to settle bypasses that throttle, at ~100ms of
      // extra HMR latency.
      awaitWriteFinish: { stabilityThreshold: 100, pollInterval: 20 },
    },
    // HMR goes through nginx on the stack's published HTTPS port, not Vite's 3000.
    hmr: {
      protocol: 'wss',
      host: 'localhost',
      clientPort: Number(process.env.DF_HTTPS_PORT || 443),
      path: '/__vite_hmr',
    },
    // Warm up frequently used files for faster initial loads
    warmup: {
      clientFiles: [
        './app/root.tsx',
        './app/routes/*.tsx',
        './app/components/**/*.tsx',
        ...NOT_TESTS,
      ],
    },
  },
  optimizeDeps: {
    // React Router passes no scan entries, so without these the startup scan
    // finds nothing and every dep outside `include` is discovered at runtime.
    // The scanner follows the routes' lazy imports into pages/ and features/.
    entries: [
      'app/entry.client.tsx',
      'app/root.tsx',
      'app/routes/*.tsx',
      ...NOT_TESTS,
    ],
    // Pre-bundle these dependencies for faster cold starts
    // Anything missing here that a route imports gets discovered after the
    // initial crawl, and Vite then re-optimizes and bumps the ?v= hash on
    // EVERY dep. Requests already in flight for the old hash 504 with
    // "Outdated Optimize Dep", so the route chunk never loads and the page
    // renders the navbar and nothing else. CI hit exactly that in
    // edit-user/tournament-edit as a 30s timeout, with the frontend log showing
    // "new dependencies optimized: i18next / optimized dependencies changed.
    // reloading" and 504s on react-dom_client.js and react-router_dom.js.
    include: [
      // React core. Subpath entries matter as much as the bare package names —
      // Vite gives each its own optimizer entry (react-dom_client.js).
      'react',
      'react-dom',
      'react-dom/client',
      'react/jsx-runtime',
      'react/jsx-dev-runtime',
      'react-router',
      'react-router-dom',
      // i18n — imported from entry.client.tsx and the navbar, but was absent
      // here and so was always discovered late. This is the one that fired.
      'i18next',
      'react-i18next',
      'remix-i18next/react',
      // Heavy UI libraries
      '@xyflow/react',
      'framer-motion',
      // Note: elkjs excluded - has optional web-worker dep that breaks optimization
      // Data/state management
      '@tanstack/react-query',
      '@tanstack/react-table',
      'zustand',
      'axios',
      // Form handling
      'react-hook-form',
      '@hookform/resolvers',
      'zod',
      // UI components (Radix)
      '@radix-ui/react-dialog',
      '@radix-ui/react-dropdown-menu',
      '@radix-ui/react-popover',
      '@radix-ui/react-select',
      '@radix-ui/react-tabs',
      '@radix-ui/react-tooltip',
      '@radix-ui/react-alert-dialog',
      '@radix-ui/react-avatar',
      '@radix-ui/react-collapsible',
      '@radix-ui/react-hover-card',
      '@radix-ui/react-label',
      '@radix-ui/react-progress',
      '@radix-ui/react-scroll-area',
      '@radix-ui/react-separator',
      '@radix-ui/react-slider',
      '@radix-ui/react-slot',
      '@radix-ui/react-toggle',
      '@radix-ui/react-toggle-group',
      // Icons (large bundles)
      'lucide-react',
      '@iconify/react',
      // Utilities
      'clsx',
      'tailwind-merge',
      'class-variance-authority',
      'date-fns',
      'sonner',
      'cmdk',
      '@headlessui/react',
      // Dota data
      'dotaconstants',
      // Changelog
      'react-markdown',
    ],
    // Force re-optimization when starting fresh
    force: process.env.VITE_FORCE_OPTIMIZE === 'true',
  },
});
