// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import { HeroGrid } from '../HeroGrid';
import { initialChatState } from '../chat/chatState';
import type { HeroDraftPresentation } from '../presentation';
import { HeroDraftPresentationProvider } from '../presentation';
import {
  DEADLOCK_ASSET_BASE,
  DEADLOCK_PRESENTATION,
  SYNTHETIC_PRESENTATION,
} from '../presentation/__tests__/fixtures';
import type { HeroDraft } from '../types';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

const original = useHeroDraftStore.getState();
const suggestHero = vi.fn(() => null);
const unsuggestHero = vi.fn(() => null);

beforeEach(() => {
  vi.clearAllMocks();
  useHeroDraftStore.setState({
    draft: { rounds: [{ hero_id: 9001 }] } as unknown as HeroDraft,
    chat: { ...initialChatState },
    searchQuery: '',
    selectedHeroId: null,
    chatPanelInset: 0,
    suggestHero,
    unsuggestHero,
  });
});
afterEach(() => useHeroDraftStore.setState(original, true));

const hero = (id: number) => screen.getByTestId(`herodraft-hero-${id}`);
const presentation: HeroDraftPresentation = {
  ...SYNTHETIC_PRESENTATION,
  catalog: {
    ...SYNTHETIC_PRESENTATION.catalog,
    matchesSearch: (id, query) =>
      (id === 1 && query === 'alias') ||
      SYNTHETIC_PRESENTATION.catalog.matchesSearch(id, query),
  },
};

function grid(value = presentation, disabled = false, onHeroClick = vi.fn()) {
  return (
    <HeroDraftPresentationProvider value={value}>
      <HeroGrid
        onHeroClick={onHeroClick}
        disabled={disabled}
        showActionButton={false}
        currentAction="pick"
        isMyTurn={false}
        canSuggest={!disabled}
      />
    </HeroDraftPresentationProvider>
  );
}

describe('HeroGrid scoped presentation', () => {
  it('renders supplied groups, names, icons and round availability without Dota metadata', () => {
    const onHeroClick = vi.fn();
    render(grid(presentation, false, onHeroClick));
    expect(
      screen.getByTestId('herodraft-attr-label-test-group'),
    ).toHaveTextContent('Test Group');
    expect(screen.getByTestId('herodraft-attr-section-test-group')).toHaveClass(
      'bg-muted',
    );
    expect(screen.queryByTestId('herodraft-attr-section-str')).toBeNull();
    expect(hero(1)).toHaveAttribute('data-hero-name', 'Synthetic One');
    expect(within(hero(1)).getByRole('img')).toHaveAttribute(
      'src',
      '/synthetic-one-icon.png',
    );
    expect(screen.queryByAltText('Anti-Mage')).toBeNull();
    expect(hero(1)).toHaveAttribute('data-hero-available', 'true');
    expect(hero(9001)).toHaveAttribute('data-hero-available', 'false');
    fireEvent.click(hero(9001));
    expect(useHeroDraftStore.getState().selectedHeroId).toBeNull();
    expect(onHeroClick).not.toHaveBeenCalled();
  });

  it('renders Deadlock heroes with deadlock-api icons in one group and searches by name', () => {
    const { container } = render(grid(DEADLOCK_PRESENTATION));
    expect(screen.getByTestId('herodraft-attr-label-heroes')).toHaveTextContent(
      'Heroes',
    );
    expect(
      within(screen.getByTestId('herodraft-attr-grid-heroes')).getAllByRole(
        'button',
      ),
    ).toHaveLength(DEADLOCK_PRESENTATION.catalog.heroes.length);
    expect(
      within(hero(2)).getByRole('img', { name: 'Deadman Danny' }),
    ).toHaveAttribute('src', `${DEADLOCK_ASSET_BASE}/test_hero_2_sm.webp`);
    expect(
      container.querySelectorAll('[data-testid="hero-visual"] img'),
    ).toHaveLength(DEADLOCK_PRESENTATION.catalog.heroes.length);
    fireEvent.error(within(hero(2)).getByRole('img'));
    expect(within(hero(2)).getByTestId('hero-name-tile')).toHaveTextContent(
      'Deadman Danny',
    );
    expect(within(hero(2)).getByRole('img')).toHaveAttribute(
      'aria-label',
      'Deadman Danny',
    );
    fireEvent.change(screen.getByTestId('herodraft-hero-search'), {
      target: { value: 'eclair' },
    });
    expect(hero(4)).toHaveClass('ring-search-match');
    expect(hero(2)).toHaveClass('opacity-30');
  });

  it('delegates alias search and updates metadata and search when the provider changes', () => {
    const { rerender } = render(grid());
    fireEvent.change(screen.getByTestId('herodraft-hero-search'), {
      target: { value: 'alias' },
    });
    expect(hero(1)).toHaveClass('ring-search-match');
    expect(hero(1)).not.toHaveClass('opacity-30');
    const updated: HeroDraftPresentation = {
      ...presentation,
      catalog: {
        ...presentation.catalog,
        heroes: presentation.catalog.heroes.map((entry) => ({
          ...entry,
          name: 'Updated Hero',
          iconUrl: '/updated-icon.png',
          groupId: 'updated-group',
        })),
        groups: [
          {
            id: 'updated-group',
            label: 'Updated Group',
            className: 'bg-muted',
          },
        ],
        matchesSearch: (_id, query) => query === 'updated-alias',
      },
    };
    rerender(grid(updated));
    expect(
      screen.queryByTestId('herodraft-attr-section-test-group'),
    ).toBeNull();
    expect(
      screen.getByTestId('herodraft-attr-label-updated-group'),
    ).toHaveTextContent('Updated Group');
    expect(hero(1)).toHaveAttribute('data-hero-name', 'Updated Hero');
    expect(within(hero(1)).getByRole('img')).toHaveAttribute(
      'src',
      '/updated-icon.png',
    );
    expect(hero(1)).toHaveClass('opacity-30');
    expect(hero(1)).not.toHaveClass('ring-search-match');
    fireEvent.change(screen.getByTestId('herodraft-hero-search'), {
      target: { value: 'updated-alias' },
    });
    expect(hero(1)).toHaveClass('ring-search-match');
    expect(hero(1)).not.toHaveClass('opacity-30');
  });

  it('keeps teammate clicks as selection callbacks without confirming an action', () => {
    const onHeroClick = vi.fn();
    render(grid(presentation, false, onHeroClick));
    fireEvent.click(hero(1));
    expect(useHeroDraftStore.getState().selectedHeroId).toBe(1);
    expect(onHeroClick).toHaveBeenCalledExactlyOnceWith(1);
    expect(screen.queryByTestId('herodraft-confirm-dialog')).toBeNull();
    expect(suggestHero).not.toHaveBeenCalled();
    expect(unsuggestHero).not.toHaveBeenCalled();
  });

  it('does not grant spectators clicks or suggestions and leaves chat/menu Enter alone', () => {
    const onHeroClick = vi.fn();
    render(
      <>
        {grid(presentation, true, onHeroClick)}
        <div data-herodraft-chat="">
          <button type="button" data-testid="chat-control">
            Chat
          </button>
        </div>
        <div role="menu">
          <div role="menuitem" tabIndex={-1} data-testid="menu-control">
            Menu
          </div>
        </div>
      </>,
    );
    fireEvent.click(hero(1));
    fireEvent.contextMenu(hero(1));
    expect(screen.queryByTestId('herodraft-hero-suggest-menu')).toBeNull();
    for (const id of ['chat-control', 'menu-control']) {
      const control = screen.getByTestId(id);
      control.focus();
      fireEvent.keyDown(control, { key: 'Enter' });
      expect(document.activeElement).toBe(control);
    }
    expect(useHeroDraftStore.getState().selectedHeroId).toBeNull();
    expect(onHeroClick).not.toHaveBeenCalled();
    expect(suggestHero).not.toHaveBeenCalled();
    expect(unsuggestHero).not.toHaveBeenCalled();
  });
});
