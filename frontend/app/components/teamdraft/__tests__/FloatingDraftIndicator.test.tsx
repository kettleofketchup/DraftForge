// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import type { ComponentType } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ActiveDraftType } from '~/components/user';
import { useUserStore } from '~/store/userStore';
import {
  FloatingDraftIndicator,
  FloatingDraftSpacer,
} from '../FloatingDraftIndicator';

const motionPref = vi.hoisted(() => ({ reduce: false }));

vi.mock('framer-motion', () => ({
  useReducedMotion: () => motionPref.reduce,
  motion: {
    create:
      (Inner: ComponentType<Record<string, unknown>>) =>
      ({
        animate,
        transition,
        ...rest
      }: Record<string, unknown> & {
        transition?: { repeat?: number };
      }) => (
        <Inner
          {...rest}
          data-animate={animate ? 'pulse' : 'none'}
          data-repeat={String(transition?.repeat ?? 0)}
        />
      ),
  },
}));

const TEAM: ActiveDraftType = {
  type: 'team_draft',
  tournament_pk: 7,
  draft_state: 'in_progress',
};
const HERO: ActiveDraftType = {
  type: 'hero_draft',
  tournament_pk: 7,
  game_pk: 3,
  herodraft_pk: 12,
  draft_state: 'drafting',
};

function renderAt(path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <FloatingDraftSpacer />
      <FloatingDraftIndicator />
    </MemoryRouter>,
  );
}

function setDrafts(drafts: ActiveDraftType[]): void {
  useUserStore.setState({
    currentUser: { pk: 1, username: 'cap', active_drafts: drafts },
  } as never);
}

const fab = () => screen.queryByTestId('floating-draft-indicator');
const spacer = () => screen.queryByTestId('floating-draft-spacer');

afterEach(() => {
  useUserStore.setState({ currentUser: null } as never);
  motionPref.reduce = false;
});

describe('FloatingDraftIndicator', () => {
  it('renders the button and reserves room for it', () => {
    setDrafts([TEAM]);
    renderAt('/events');
    expect(fab()?.getAttribute('href')).toBe('/tournament/7/teams/draft');
    expect(spacer()).toBeTruthy();
  });

  it('renders neither without active drafts', () => {
    setDrafts([]);
    renderAt('/events');
    expect(fab()).toBeNull();
    expect(spacer()).toBeNull();
  });

  it('renders neither on the page of its only draft', () => {
    setDrafts([TEAM]);
    renderAt('/tournament/7/teams/draft');
    expect(fab()).toBeNull();
    expect(spacer()).toBeNull();
  });

  it('renders neither on the hero draft page of its only draft', () => {
    setDrafts([HERO]);
    renderAt('/herodraft/12');
    expect(fab()).toBeNull();
    expect(spacer()).toBeNull();
  });

  it('points at the other draft when one is on screen', () => {
    setDrafts([TEAM, HERO]);
    renderAt('/tournament/7/teams/draft');
    expect(fab()?.getAttribute('href')).toBe('/herodraft/12');
    expect(fab()?.textContent).toContain('Active Hero Draft');
    expect(spacer()).toBeTruthy();
  });

  it('stays on another hero draft page', () => {
    setDrafts([HERO]);
    renderAt('/herodraft/13');
    expect(fab()?.getAttribute('href')).toBe('/herodraft/12');
  });

  it('pulses by default', () => {
    setDrafts([TEAM]);
    renderAt('/events');
    expect(fab()?.getAttribute('data-animate')).toBe('pulse');
    expect(fab()?.getAttribute('data-repeat')).toBe('Infinity');
  });

  it('drops the pulse under reduced motion', () => {
    motionPref.reduce = true;
    setDrafts([TEAM]);
    renderAt('/events');
    expect(fab()?.getAttribute('data-animate')).toBe('none');
    expect(fab()?.getAttribute('data-repeat')).toBe('0');
  });
});
