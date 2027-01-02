// @vitest-environment jsdom
import { QueryClient } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import api from '~/components/api/axios';
import { orgThemeKey } from '~/features/org-theme/api';

import { setOrgThemesAllowed } from '../cookies';
import { WARM_MS, warmOrgTheme } from '../warm';
import { ORG_THEME } from './firstPaintCases';

const ORG = 11;
const get = vi.spyOn(api, 'get');
let client: QueryClient;

beforeEach(() => {
  vi.useFakeTimers();
  get.mockReset();
  setOrgThemesAllowed(true);
  client = new QueryClient();
});
afterEach(() => {
  vi.useRealTimers();
  setOrgThemesAllowed(true);
  client.clear();
});

async function settledAfter(promise: Promise<void>, ms: number) {
  let settled = false;
  void promise.then(() => (settled = true));
  await vi.advanceTimersByTimeAsync(ms);
  return settled;
}

describe('warmOrgTheme', () => {
  it('fills the cache', async () => {
    get.mockResolvedValue({ data: { organization_pk: ORG, theme: ORG_THEME } });
    expect(await settledAfter(warmOrgTheme(client, ORG), 1)).toBe(true);
    expect(client.getQueryData(orgThemeKey(ORG))).toEqual(ORG_THEME);
  });

  it('gives up waiting on a request that hangs', async () => {
    get.mockReturnValue(new Promise(() => undefined));
    const warmed = warmOrgTheme(client, ORG);
    expect(await settledAfter(warmed, WARM_MS - 1)).toBe(false);
    expect(await settledAfter(warmed, 1)).toBe(true);
  });

  it('resolves when the request fails', async () => {
    get.mockRejectedValue(new Error('nope'));
    expect(await settledAfter(warmOrgTheme(client, ORG), 1)).toBe(true);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('does not wait longer for a retry', async () => {
    client.setDefaultOptions({ queries: { retry: 1 } });
    get.mockRejectedValue(new Error('nope'));
    expect(await settledAfter(warmOrgTheme(client, ORG), WARM_MS)).toBe(true);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it.each([ORG_THEME, null])('returns at once for cached %j', async (theme) => {
    client.setQueryData(orgThemeKey(ORG), theme);
    await warmOrgTheme(client, ORG);
    expect(get).not.toHaveBeenCalled();
  });

  it('requests nothing after the opt-out', async () => {
    setOrgThemesAllowed(false);
    await warmOrgTheme(client, ORG);
    expect(get).not.toHaveBeenCalled();
  });

  it.each([null, undefined])('requests nothing for %s', async (orgId) => {
    await warmOrgTheme(client, orgId);
    expect(get).not.toHaveBeenCalled();
  });
});
