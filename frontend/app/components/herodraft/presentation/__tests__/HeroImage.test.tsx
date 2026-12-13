// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { HeroImage } from '../HeroImage';

afterEach(cleanup);

describe('HeroImage', () => {
  it('renders the URL for the requested size as an img', () => {
    const hero = { name: 'Axe', iconUrl: '/icon.png', portraitUrl: '/p.png' };
    const { rerender } = render(<HeroImage hero={hero} size="icon" />);
    expect(screen.getByAltText('Axe')).toHaveAttribute('src', '/icon.png');
    rerender(<HeroImage hero={hero} size="portrait" />);
    expect(screen.getByAltText('Axe')).toHaveAttribute('src', '/p.png');
    expect(screen.getByTestId('hero-visual')).toContainElement(
      screen.getByAltText('Axe'),
    );
    expect(screen.queryByTestId('hero-name-tile')).toBeNull();
  });

  it('renders a full-name tile when the URL is null', () => {
    const { container } = render(
      <HeroImage
        hero={{ name: 'Deadman Danny', iconUrl: null, portraitUrl: null }}
        size="icon"
        className="size-8"
      />,
    );
    const tile = screen.getByTestId('hero-name-tile');
    expect(tile).toHaveAttribute('role', 'img');
    expect(tile).toHaveAttribute('aria-label', 'Deadman Danny');
    expect(tile).toHaveAttribute('title', 'Deadman Danny');
    expect(tile).toHaveTextContent('Deadman Danny');
    expect(tile).toHaveClass('bg-muted', 'text-muted-foreground', 'size-8');
    expect(container.querySelector('img')).toBeNull();
  });

  it('distinguishes heroes that share an initial', () => {
    render(
      <>
        <HeroImage
          hero={{ name: 'Vyper', iconUrl: null, portraitUrl: null }}
          size="icon"
        />
        <HeroImage
          hero={{ name: 'Vindicta', iconUrl: null, portraitUrl: null }}
          size="icon"
        />
      </>,
    );
    expect(
      screen.getAllByTestId('hero-name-tile').map((tile) => tile.textContent),
    ).toEqual(['Vyper', 'Vindicta']);
  });

  it('falls back to the name when only the other size has a URL', () => {
    render(
      <HeroImage
        hero={{ name: 'Vyper', iconUrl: '/icon.png', portraitUrl: null }}
        size="portrait"
      />,
    );
    expect(screen.getByTestId('hero-name-tile')).toHaveTextContent('Vyper');
  });

  it('swaps a failed image for the name tile and retries a new URL', () => {
    const hero = { name: 'Lady Geist', iconUrl: '/a.webp', portraitUrl: null };
    const { rerender } = render(<HeroImage hero={hero} size="icon" />);
    fireEvent.error(screen.getByAltText('Lady Geist'));
    const tile = screen.getByTestId('hero-name-tile');
    expect(tile).toHaveTextContent('Lady Geist');
    expect(tile).toHaveAccessibleName('Lady Geist');
    expect(tile).toHaveAttribute('title', 'Lady Geist');
    expect(screen.queryByAltText('Lady Geist')).toBeNull();
    rerender(<HeroImage hero={{ ...hero, iconUrl: '/b.webp' }} size="icon" />);
    expect(screen.getByAltText('Lady Geist')).toHaveAttribute('src', '/b.webp');
  });

  it('renders an unknown tile for a missing hero', () => {
    render(<HeroImage hero={undefined} size="icon" />);
    const tile = screen.getByTestId('hero-name-tile');
    expect(tile).toHaveAttribute('aria-label', 'Unknown Hero');
    expect(tile).toHaveTextContent('?');
  });

  it('hides decorative visuals from assistive technology', () => {
    const { rerender } = render(
      <HeroImage
        hero={{ name: 'Axe', iconUrl: '/icon.png', portraitUrl: null }}
        size="icon"
        decorative
      />,
    );
    expect(
      screen.getByTestId('hero-visual').querySelector('img'),
    ).toHaveAttribute('alt', '');
    rerender(
      <HeroImage
        hero={{ name: 'Vyper', iconUrl: null, portraitUrl: null }}
        size="icon"
        decorative
      />,
    );
    const tile = screen.getByTestId('hero-name-tile');
    expect(tile).toHaveAttribute('aria-hidden', 'true');
    expect(tile).not.toHaveAttribute('role');
  });
});
