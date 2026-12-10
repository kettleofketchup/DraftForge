// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DotaProfileFriendIdNote } from '~/components/player/DotaProfileCard';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';

vi.mock('~/components/api/userAPI', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  fetchCurrentUser: () => new Promise(() => {}),
}));

afterEach(() => cleanup());

function renderNote(
  profile: {
    steam_account_verified?: boolean;
    steam_account_verified_org_name?: string | null;
  },
  staffView = false,
) {
  useUserStore.setState({
    currentUser: { pk: 5, username: 'me' } as UserType,
  });
  render(
    <MemoryRouter>
      <DotaProfileFriendIdNote profile={profile} staffView={staffView} />
    </MemoryRouter>,
  );
  return screen.getByTestId('dota-profile-friend-id-note');
}

describe('DotaProfileFriendIdNote', () => {
  it('points the owner at the profile Friend ID editor', () => {
    const note = renderNote({ steam_account_verified: false });
    expect(note.textContent).toBe('Change it from your profile');
    expect(
      screen
        .getByTestId('dota-profile-friend-id-profile-link')
        .getAttribute('href'),
    ).toBe('/user/5?edit=true');
    expect(note.textContent).not.toContain('Contact an admin');
  });

  it('tells staff the member changes it', () => {
    const note = renderNote({ steam_account_verified: false }, true);
    expect(note.textContent).toBe(
      'The member can change it from their profile',
    );
    expect(
      screen.queryByTestId('dota-profile-friend-id-profile-link'),
    ).toBeNull();
  });

  it('keeps the verifier wording for a verified ID', () => {
    expect(
      renderNote({
        steam_account_verified: true,
        steam_account_verified_org_name: 'Test Org',
      }).textContent,
    ).toBe('Verified by Test Org, contact them to change it');
  });

  it('falls back to site staff when no org verified it', () => {
    expect(renderNote({ steam_account_verified: true }).textContent).toBe(
      'Verified by site staff, contact them to change it',
    );
  });
});
