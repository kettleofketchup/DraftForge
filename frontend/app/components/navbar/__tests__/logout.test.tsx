// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render as renderView,
  screen,
} from '@testing-library/react';
import type { ReactElement } from 'react';

import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ProfileButton } from '../login';

function render(view: ReactElement, client: QueryClient = new QueryClient()) {
  return renderView(
    <QueryClientProvider client={client}>{view}</QueryClientProvider>,
  );
}

const { logout, clearUser } = vi.hoisted(() => ({
  logout: vi.fn<() => Promise<void>>(),
  clearUser: vi.fn<() => void>(),
}));

vi.mock('~/components/api/api', () => ({ logout }));
vi.mock('~/store/userStore', () => ({
  useUserStore: (selector: (state: object) => unknown) =>
    selector({ currentUser: { pk: 7, username: 'viewer' }, clearUser }),
}));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock('~/components/teamdraft/DraftNotificationBadge', () => ({
  DraftNotificationBadge: () => null,
}));
vi.mock('~/components/user/UserAvatar', () => ({ UserAvatar: () => null }));
vi.mock('~/components/ui/dropdown-menu', () => {
  const Pass = ({ children }: { children?: ReactNode }) => (
    <div>{children}</div>
  );
  return {
    DropdownMenu: Pass,
    DropdownMenuContent: Pass,
    DropdownMenuItem: Pass,
    DropdownMenuLabel: Pass,
    DropdownMenuSeparator: () => null,
    DropdownMenuTrigger: Pass,
  };
});

describe('ProfileButton logout', () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it('clears the signed-in user only after the server session is gone', async () => {
    let finish: () => void = () => {};
    logout.mockReturnValue(new Promise<void>((resolve) => (finish = resolve)));
    render(
      <MemoryRouter>
        <ProfileButton />
      </MemoryRouter>,
    );

    expect(screen.getByTestId('navbarSurveysButton').getAttribute('href')).toBe(
      '/surveys',
    );
    fireEvent.click(screen.getByTestId('navbarLogoutButton'));
    expect(logout).toHaveBeenCalledTimes(1);
    expect(clearUser).not.toHaveBeenCalled();

    await act(async () => finish());
    expect(clearUser).toHaveBeenCalledTimes(1);
  });

  it('still clears the user when the logout request fails', async () => {
    logout.mockRejectedValue(new Error('network'));
    const client = new QueryClient();
    client.setQueryData(['user', 42], { pk: 42, email: 'x@example.test' });
    render(
      <MemoryRouter>
        <ProfileButton />
      </MemoryRouter>,
      client,
    );

    await act(async () => {
      fireEvent.click(screen.getByTestId('navbarLogoutButton'));
    });
    expect(clearUser).toHaveBeenCalledTimes(1);
    expect(client.getQueryData(['user', 42])).toBeUndefined();
  });

  it('removes cached user detail queries on logout', async () => {
    let finish: () => void = () => {};
    logout.mockReturnValue(new Promise<void>((resolve) => (finish = resolve)));
    const client = new QueryClient();
    client.setQueryData(['user', 42], { pk: 42, email: 'x@example.test' });
    render(
      <MemoryRouter>
        <ProfileButton />
      </MemoryRouter>,
      client,
    );

    fireEvent.click(screen.getByTestId('navbarLogoutButton'));
    await act(async () => finish());
    expect(client.getQueryData(['user', 42])).toBeUndefined();
  });
});
