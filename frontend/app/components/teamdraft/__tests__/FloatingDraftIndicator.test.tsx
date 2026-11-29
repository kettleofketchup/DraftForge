// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it } from 'vitest';
import { useUserStore } from '~/store/userStore';
import {
  FloatingDraftIndicator,
  FloatingDraftSpacer,
} from '../FloatingDraftIndicator';

const DRAFT = {
  type: 'team_draft',
  tournament_pk: 7,
  draft_state: 'in_progress',
};

function renderAt(path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <FloatingDraftSpacer />
      <FloatingDraftIndicator />
    </MemoryRouter>,
  );
}

function setDrafts(drafts: (typeof DRAFT)[]): void {
  useUserStore.setState({
    currentUser: { pk: 1, username: 'cap', active_drafts: drafts },
  } as never);
}

afterEach(() => {
  useUserStore.setState({ currentUser: null } as never);
});

describe('FloatingDraftIndicator', () => {
  it('renders the button and reserves room for it', () => {
    setDrafts([DRAFT]);
    renderAt('/events');
    expect(screen.getByTestId('floating-draft-indicator')).toBeTruthy();
    expect(screen.getByTestId('floating-draft-spacer')).toBeTruthy();
  });

  it('renders neither without active drafts', () => {
    setDrafts([]);
    renderAt('/events');
    expect(screen.queryByTestId('floating-draft-indicator')).toBeNull();
    expect(screen.queryByTestId('floating-draft-spacer')).toBeNull();
  });

  it('renders neither on the team draft page', () => {
    setDrafts([DRAFT]);
    renderAt('/tournament/7/teams/draft');
    expect(screen.queryByTestId('floating-draft-indicator')).toBeNull();
    expect(screen.queryByTestId('floating-draft-spacer')).toBeNull();
  });
});
