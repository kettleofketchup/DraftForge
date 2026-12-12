// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { HeroDraftPresentation } from '../../presentation';
import { HeroDraftPresentationProvider } from '../../presentation';
import {
  DEADLOCK_ASSET_BASE,
  DEADLOCK_PRESENTATION,
  SYNTHETIC_PRESENTATION,
} from '../../presentation/__tests__/fixtures';
import type { ChatMessage } from '../../types';
import { ChatMessageRow } from '../ChatMessageRow';
import { ChatPreview } from '../ChatPreview';
import { HeroSuggestMenu } from '../HeroSuggestMenu';

const message = (extra: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 'suggestion',
  channel: 'team',
  team_id: 12,
  kind: 'suggest_pick',
  hero_id: 1,
  body: '',
  created_at: '2026-11-20T18:00:00.000000Z',
  sender: { pk: 6, username: 'teammate', nickname: null, avatar: null },
  ...extra,
});

const updatedHero = {
  ...SYNTHETIC_PRESENTATION.catalog.heroes[0],
  name: 'Updated One',
  iconUrl: '/updated-icon.png',
};
const updated: HeroDraftPresentation = {
  ...SYNTHETIC_PRESENTATION,
  catalog: {
    ...SYNTHETIC_PRESENTATION.catalog,
    getHero: (id) => (id === 1 ? updatedHero : undefined),
  },
};

function preview(m: ChatMessage) {
  return (
    <ChatPreview
      lines={[{ key: m.id, message: m, count: 1, expiresAt: 10000 }]}
      now={0}
    />
  );
}

describe('scoped chat presentation', () => {
  it.each(['suggest_pick', 'suggest_ban'] as const)(
    'resolves %s and its preview from the same record',
    (kind) => {
      const m = message({ kind });
      const onHeroClick = vi.fn();
      render(
        <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
          <ChatMessageRow message={m} onHeroClick={onHeroClick} />
          {preview(m)}
        </HeroDraftPresentationProvider>,
      );
      const suggestion = screen.getByTestId(
        'herodraft-chat-suggestion-suggestion',
      );
      expect(suggestion).toHaveTextContent('Synthetic One');
      expect(suggestion.querySelector('img')).toHaveAttribute(
        'src',
        '/synthetic-one-icon.png',
      );
      expect(screen.getByTestId('herodraft-chat-preview')).toHaveTextContent(
        'Synthetic One',
      );
      fireEvent.click(suggestion);
      expect(onHeroClick).toHaveBeenCalledWith(1);
      expect(screen.queryByText('Anti-Mage')).toBeNull();
    },
  );

  it.each(['unsuggest_pick', 'unsuggest_ban'] as const)(
    'renders %s with the scoped struck-through name',
    (kind) => {
      render(
        <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
          <ChatMessageRow message={message({ kind })} />
        </HeroDraftPresentationProvider>,
      );
      expect(screen.getByText('Synthetic One')).toHaveClass('line-through');
    },
  );

  it('updates memoized suggestion, withdrawal and preview with identical message and callback props', () => {
    const m = message();
    const withdrawal = message({ id: 'withdrawal', kind: 'unsuggest_pick' });
    const onHeroClick = vi.fn();
    const content = (
      <>
        <ChatMessageRow message={m} onHeroClick={onHeroClick} />
        <ChatMessageRow message={withdrawal} onHeroClick={onHeroClick} />
        {preview(m)}
      </>
    );
    const tree = (value: HeroDraftPresentation) => (
      <HeroDraftPresentationProvider value={value}>
        {content}
      </HeroDraftPresentationProvider>
    );
    const { rerender } = render(tree(SYNTHETIC_PRESENTATION));
    expect(screen.getAllByText('Synthetic One')).toHaveLength(3);
    rerender(tree(updated));
    expect(
      screen.getByTestId('herodraft-chat-suggestion-suggestion'),
    ).toHaveTextContent('Updated One');
    expect(
      screen
        .getByTestId('herodraft-chat-suggestion-suggestion')
        .querySelector('img'),
    ).toHaveAttribute('src', '/updated-icon.png');
    expect(
      screen.getByTestId('herodraft-chat-withdrawal-withdrawal'),
    ).toHaveTextContent('Updated One');
    expect(screen.getByTestId('herodraft-chat-preview')).toHaveTextContent(
      'Updated One',
    );
    expect(screen.queryByText('Synthetic One')).toBeNull();
  });

  it('keeps unknown names and unknown tiles without looking up a Dota-only ID', () => {
    const m = message({ hero_id: 2 });
    render(
      <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
        <ChatMessageRow message={m} />
        <ChatMessageRow
          message={message({
            id: 'withdrawal',
            kind: 'unsuggest_ban',
            hero_id: 2,
          })}
        />
        {preview(m)}
        <HeroSuggestMenu enabled onSuggest={vi.fn()}>
          <div
            data-testid="target"
            data-hero-id="2"
            data-hero-available="true"
          />
        </HeroSuggestMenu>
      </HeroDraftPresentationProvider>,
    );
    expect(
      screen.getByTestId('herodraft-chat-suggestion-suggestion'),
    ).toHaveTextContent('Unknown Hero');
    expect(
      screen
        .getByTestId('herodraft-chat-suggestion-suggestion')
        .querySelector('img'),
    ).toBeNull();
    expect(
      within(
        screen.getByTestId('herodraft-chat-suggestion-suggestion'),
      ).getByTestId('hero-name-tile'),
    ).toHaveTextContent('?');
    expect(
      screen.getByTestId('herodraft-chat-withdrawal-withdrawal'),
    ).toHaveTextContent('Unknown Hero');
    expect(screen.getByTestId('herodraft-chat-preview')).toHaveTextContent(
      'Unknown Hero',
    );
    fireEvent.contextMenu(screen.getByTestId('target'));
    const menu = screen.getByRole('menu');
    expect(menu).toHaveTextContent('Unknown Hero');
    expect(menu.querySelector('img')).toBeNull();
    expect(within(menu).getByTestId('hero-name-tile')).toHaveTextContent('?');
    expect(screen.queryByText('Axe')).toBeNull();
  });

  it('preserves catalog context through the menu portal, updates and permission changes', () => {
    const onSuggest = vi.fn();
    const onUnsuggest = vi.fn();
    const tree = (
      value: HeroDraftPresentation,
      enabled = true,
      available = true,
    ) => (
      <HeroDraftPresentationProvider value={value}>
        <div data-testid="provider-tree">
          <HeroSuggestMenu
            enabled={enabled}
            onSuggest={onSuggest}
            onUnsuggest={onUnsuggest}
            ownSuggestions={() => ({ pick: false, ban: true })}
          >
            <div
              data-testid="target"
              data-hero-id="1"
              data-hero-available={String(available)}
            />
          </HeroSuggestMenu>
        </div>
      </HeroDraftPresentationProvider>
    );
    const { rerender } = render(tree(SYNTHETIC_PRESENTATION));
    fireEvent.contextMenu(screen.getByTestId('target'));
    const menu = screen.getByRole('menu');
    expect(within(menu).getByText('Synthetic One')).toBeInTheDocument();
    expect(menu.querySelector('img')).toHaveAttribute(
      'src',
      '/synthetic-one-icon.png',
    );
    expect(screen.getByTestId('provider-tree')).not.toContainElement(menu);
    rerender(tree(updated));
    expect(menu).toHaveTextContent('Updated One');
    expect(menu.querySelector('img')).toHaveAttribute(
      'src',
      '/updated-icon.png',
    );
    fireEvent.click(screen.getByTestId('herodraft-hero-suggest-pick'));
    expect(onSuggest).toHaveBeenCalledWith('suggest_pick', 1);
    fireEvent.contextMenu(screen.getByTestId('target'));
    fireEvent.click(screen.getByTestId('herodraft-hero-unsuggest-ban'));
    expect(onUnsuggest).toHaveBeenCalledWith('suggest_ban', 1);
    onSuggest.mockClear();
    rerender(tree(updated, true, false));
    fireEvent.contextMenu(screen.getByTestId('target'));
    expect(screen.getByTestId('herodraft-hero-suggest-pick')).toHaveAttribute(
      'data-disabled',
    );
    fireEvent.click(screen.getByTestId('herodraft-hero-suggest-pick'));
    expect(onSuggest).not.toHaveBeenCalled();
    rerender(tree(updated, false));
    expect(screen.queryByRole('menu')).toBeNull();
    expect(fireEvent.contextMenu(screen.getByTestId('target'))).toBe(true);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('renders Deadlock suggestions and the suggest menu with deadlock-api icons', () => {
    const { container } = render(
      <HeroDraftPresentationProvider value={DEADLOCK_PRESENTATION}>
        <ChatMessageRow message={message({ hero_id: 2 })} />
        {preview(message({ hero_id: 2 }))}
        <HeroSuggestMenu enabled onSuggest={vi.fn()}>
          <div
            data-testid="target"
            data-hero-id="1"
            data-hero-available="true"
          />
        </HeroSuggestMenu>
      </HeroDraftPresentationProvider>,
    );
    const suggestion = screen.getByTestId(
      'herodraft-chat-suggestion-suggestion',
    );
    expect(suggestion).toHaveTextContent('Deadman Danny');
    expect(suggestion.querySelector('img')).toHaveAttribute(
      'src',
      `${DEADLOCK_ASSET_BASE}/test_hero_2_sm.webp`,
    );
    expect(screen.getByTestId('herodraft-chat-preview')).toHaveTextContent(
      'Deadman Danny',
    );
    fireEvent.contextMenu(screen.getByTestId('target'));
    const menu = screen.getByRole('menu');
    expect(
      menu.querySelector('[data-testid="hero-visual"] img'),
    ).toHaveAttribute('src', `${DEADLOCK_ASSET_BASE}/test_hero_1_sm.webp`);
    expect(
      [...container.querySelectorAll('[data-testid="hero-visual"] img')].every(
        (img) => img.getAttribute('src')!.startsWith(DEADLOCK_ASSET_BASE),
      ),
    ).toBe(true);
  });

  it('leaves all-channel text and null-hero bodies unchanged', () => {
    const m = message({
      channel: 'all',
      team_id: null,
      kind: 'text',
      hero_id: null,
      body: '/all hello',
    });
    render(
      <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
        <ChatMessageRow message={m} />
        {preview(m)}
        <ChatMessageRow
          message={message({ id: 'null', hero_id: null, body: 'no hero' })}
        />
      </HeroDraftPresentationProvider>,
    );
    expect(
      screen.getByTestId('herodraft-chat-message-suggestion'),
    ).toHaveTextContent('ALL');
    expect(
      screen.getByTestId('herodraft-chat-message-suggestion'),
    ).toHaveTextContent('/all hello');
    expect(screen.getByTestId('herodraft-chat-preview')).toHaveTextContent(
      '/all hello',
    );
    expect(screen.getByTestId('herodraft-chat-message-null')).toHaveTextContent(
      'no hero',
    );
  });
});
