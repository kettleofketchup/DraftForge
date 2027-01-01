import { describe, expect, it } from 'vitest';

import { resolveRequestLocale } from '../i18n.server';

const OLD_FORMAT_ES = 'df-locale=ImVzIg%3D%3D';

type Visit = {
  acceptLanguage?: string;
  cookie?: string;
  search?: string;
  cacheLocale?: string;
};

function visit({
  acceptLanguage = 'es',
  cookie,
  search = '',
  cacheLocale,
}: Visit) {
  const headers = new Headers({ 'Accept-Language': acceptLanguage });
  if (cookie) headers.set('Cookie', cookie);
  if (cacheLocale) headers.set('X-DF-Cache-Locale', cacheLocale);
  return resolveRequestLocale(
    new Request(`https://example.test/${search}`, { headers }),
  );
}

describe('resolveRequestLocale cookie', () => {
  it.each<[string, Visit]>([
    ['first visit, key agrees', { cacheLocale: 'es' }],
    [
      'unusable cookie, key agrees',
      { cookie: 'df-locale=fr', cacheLocale: 'es' },
    ],
    ['same cookie, key agrees', { cookie: 'df-locale=es', cacheLocale: 'es' }],
    ['same cookie, no header', { cookie: 'df-locale=es' }],
  ])('is left out: %s', async (_name, input) => {
    expect(await visit(input)).toEqual({ locale: 'es', setCookie: null });
  });

  it.each<[string, Visit]>([
    ['first visit, no header', {}],
    ['first visit, key differs', { cacheLocale: 'en' }],
    ['first visit with ?lang=', { search: '?lang=es', cacheLocale: 'es' }],
    [
      'first visit with a regional ?lang=',
      { search: '?lang=es-MX', cacheLocale: 'es' },
    ],
    ['same cookie, key differs', { cookie: 'df-locale=es', cacheLocale: 'en' }],
    ['old cookie, no header', { cookie: OLD_FORMAT_ES }],
    ['old cookie, key agrees', { cookie: OLD_FORMAT_ES, cacheLocale: 'es' }],
    ['old cookie, key differs', { cookie: OLD_FORMAT_ES, cacheLocale: 'en' }],
  ])('is sent: %s', async (_name, input) => {
    const { locale, setCookie } = await visit(input);
    expect(locale).toBe('es');
    expect(setCookie).toMatch(/^df-locale=es;/);
  });
});

// The nginx column mirrors the table in scripts/nginx_tests/test_ssr_cache.py.
describe('resolveRequestLocale for the Accept-Language values nginx keys', () => {
  it.each([
    { acceptLanguage: 'es-MX,es;q=0.9', nginx: 'es', rendered: 'es' },
    { acceptLanguage: '*,es;q=0.5', nginx: 'en', rendered: 'es' },
    { acceptLanguage: 'en;q=0.5,es;q=0.9', nginx: 'en', rendered: 'es' },
    { acceptLanguage: 'es;q=0.5,en;q=0.9', nginx: 'es', rendered: 'en' },
    { acceptLanguage: 'est,en', nginx: 'es', rendered: 'en' },
    { acceptLanguage: 'en-US,en;q=0.9', nginx: 'en', rendered: 'en' },
    { acceptLanguage: 'fr', nginx: 'en', rendered: 'en' },
  ])(
    '$acceptLanguage renders $rendered under the $nginx key',
    async ({ acceptLanguage, nginx, rendered }) => {
      const direct = await visit({ acceptLanguage });
      const cached = await visit({ acceptLanguage, cacheLocale: nginx });
      expect(direct.locale).toBe(rendered);
      expect(cached.locale).toBe(rendered);
      expect(cached.setCookie === null).toBe(nginx === rendered);
    },
  );
});
