// @vitest-environment jsdom
import { render } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { buildDiscordLoginUrl } from '~/components/navbar/login';
import type { UserType } from '~/index';
import { useUserStore } from '~/store/userStore';
import EditProfileRedirect from '../editProfile';

function renderRoute() {
  return render(
    <MemoryRouter initialEntries={['/edit-profile']}>
      <Routes>
        <Route path="/edit-profile" element={<EditProfileRedirect />} />
        <Route path="/user/:pk" element={<p>profile page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('/edit-profile', () => {
  const replace = vi.fn();

  beforeEach(() => {
    replace.mockReset();
    vi.stubGlobal('location', { ...window.location, replace });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('opens the edit modal for a signed-in user', () => {
    useUserStore.setState({
      hasHydrated: true,
      currentUserStatus: 'resolved',
      currentUser: { pk: 7, username: 'player' } as UserType,
    });
    const { getByText } = renderRoute();
    expect(getByText('profile page')).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
  });

  it('waits while the current user is still loading', () => {
    useUserStore.setState({
      hasHydrated: true,
      currentUserStatus: 'loading',
      currentUser: {} as UserType,
    });
    renderRoute();
    expect(replace).not.toHaveBeenCalled();
  });

  it('sends a signed-out user through Discord login back to /edit-profile', () => {
    useUserStore.setState({
      hasHydrated: true,
      currentUserStatus: 'resolved',
      currentUser: {} as UserType,
    });
    renderRoute();
    expect(replace).toHaveBeenCalledWith(buildDiscordLoginUrl('/edit-profile'));
  });
});
