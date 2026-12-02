// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getDiscordInstallLink } from '../api';
import { useStartDiscordConnect } from '../queries';

vi.mock('../api', () => ({
  getDiscordBotStatus: vi.fn(),
  getDiscordInstallLink: vi.fn(),
}));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient();
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

afterEach(() => vi.mocked(getDiscordInstallLink).mockReset());

describe('useStartDiscordConnect', () => {
  it('requests the server management link and navigates to it', async () => {
    vi.mocked(getDiscordInstallLink).mockResolvedValue({
      url: 'https://discord.com/oauth2/authorize?permissions=301010000',
    });
    const navigate = vi.fn();
    const { result } = renderHook(
      () => useStartDiscordConnect(4, 'server_management', navigate),
      { wrapper },
    );

    await act(() => result.current.mutateAsync());

    expect(getDiscordInstallLink).toHaveBeenCalledWith(4, 'server_management');
    expect(navigate).toHaveBeenCalledWith(
      'https://discord.com/oauth2/authorize?permissions=301010000',
    );
  });

  it('defaults to the base tier', async () => {
    vi.mocked(getDiscordInstallLink).mockResolvedValue({ url: 'u' });
    const navigate = vi.fn();
    const { result } = renderHook(
      () => useStartDiscordConnect(4, undefined, navigate),
      { wrapper },
    );

    await act(() => result.current.mutateAsync());

    expect(getDiscordInstallLink).toHaveBeenCalledWith(4, 'base');
  });
});
