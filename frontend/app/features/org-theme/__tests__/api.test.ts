import { QueryClient } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: mocks }));

import { orgThemeQueryOptions, resetOrgTheme, saveOrgTheme } from '../api';

const THEME = {
  base: 'aegis' as const,
  primary: '#0f766e',
  accent: null,
  background_tint: null,
  radius: null,
  heading_font: null,
};
const answer = (theme: unknown) => ({ data: { organization_pk: 4, theme } });
const load = () =>
  new QueryClient().fetchQuery({ ...orgThemeQueryOptions(4), retry: false });

beforeEach(() => vi.resetAllMocks());

describe('organization theme api', () => {
  it.each([THEME, null])('loads %j', async (theme) => {
    mocks.get.mockResolvedValue(answer(theme));
    await expect(load()).resolves.toEqual(theme);
    expect(mocks.get.mock.calls[0][0]).toBe('/organizations/4/theme/');
  });

  it('treats a theme this build does not know as none', async () => {
    mocks.get.mockResolvedValue(answer({ ...THEME, base: 'later-theme' }));
    await expect(load()).resolves.toBeNull();
  });

  it('rejects a malformed response', async () => {
    mocks.get.mockResolvedValue({ data: '<html>' });
    await expect(load()).rejects.toThrow();
  });

  it('saves and returns the stored theme', async () => {
    const stored = { ...THEME, primary: '#0f766f' };
    mocks.put.mockResolvedValue(answer(stored));
    await expect(saveOrgTheme(4, THEME)).resolves.toEqual(stored);
    expect(mocks.put).toHaveBeenCalledWith('/organizations/4/theme/', THEME);
  });

  it('resets', async () => {
    mocks.delete.mockResolvedValue(answer(null));
    await expect(resetOrgTheme(4)).resolves.toBeNull();
    expect(mocks.delete).toHaveBeenCalledWith('/organizations/4/theme/');
  });
});
