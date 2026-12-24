// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useUserStore } from '~/store/userStore';
import { MaintainerSection } from '../MaintainerSection';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('~/components/api/axios', () => ({
  default: { get, post: vi.fn() },
}));

function renderSection() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MaintainerSection />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe('MaintainerSection', () => {
  beforeEach(() => {
    get.mockReset();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('requests only the maintainers endpoint', async () => {
    const getUsers = vi.spyOn(useUserStore.getState(), 'getUsers');
    get.mockResolvedValue({
      data: [
        {
          pk: 9,
          username: 'maint_alpha',
          avatarUrl: 'https://example.test/a.png',
        },
      ],
    });
    renderSection();
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith('/users/maintainers/'),
    );
    expect(get.mock.calls.some(([url]) => url === '/users/')).toBe(false);
    expect(getUsers).not.toHaveBeenCalled();
  });

  it('renders fallback when no maintainer', async () => {
    get.mockResolvedValue({ data: [] });
    renderSection();
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith('/users/maintainers/'),
    );
    expect(screen.getByText('KettleOfKetchup')).toBeTruthy();
    expect(screen.getByText('About Me')).toBeTruthy();
  });
});
