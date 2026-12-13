// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { HeroActionToast } from '../DraftToasts';
import {
  DEADLOCK_ASSET_BASE,
  DEADLOCK_PRESENTATION,
} from '../presentation/__tests__/fixtures';

afterEach(cleanup);

const captain = {
  pk: 1,
  username: 'captain',
  nickname: null,
  avatar: null,
  avatarUrl: 'https://example.invalid/avatar.png',
};

describe('HeroActionToast hero visual', () => {
  it('renders the deadlock-api icon for a Deadlock hero_selected toast', () => {
    const hero = DEADLOCK_PRESENTATION.catalog.getHero(2);
    render(
      <HeroActionToast
        captain={captain}
        action="picked"
        heroName={hero!.name}
        heroId={2}
        hero={hero}
      />,
    );
    const visual = screen.getByTestId('hero-visual');
    expect(visual.querySelector('img')).toHaveAttribute(
      'src',
      `${DEADLOCK_ASSET_BASE}/test_hero_2_sm.webp`,
    );
    expect(within(visual).queryByTestId('hero-name-tile')).toBeNull();
    expect(screen.getByText('Deadman Danny')).toBeInTheDocument();
  });

  it('renders the icon for a hero with an image', () => {
    render(
      <HeroActionToast
        captain={captain}
        action="banned"
        heroName="Axe"
        heroId={2}
        hero={{ name: 'Axe', iconUrl: '/axe.png', portraitUrl: null }}
      />,
    );
    expect(
      screen.getByTestId('hero-visual').querySelector('img'),
    ).toHaveAttribute('src', '/axe.png');
  });

  it('shows an unknown tile for an unknown hero and nothing for no hero', () => {
    const { rerender } = render(
      <HeroActionToast
        captain={captain}
        action="picked"
        heroName="Unknown Hero"
        heroId={99999}
        hero={undefined}
      />,
    );
    expect(screen.getByTestId('hero-name-tile')).toHaveTextContent('?');
    rerender(
      <HeroActionToast
        captain={captain}
        action="picked"
        heroName="Unknown Hero"
        heroId={null}
        hero={undefined}
      />,
    );
    expect(screen.queryByTestId('hero-visual')).toBeNull();
  });
});
