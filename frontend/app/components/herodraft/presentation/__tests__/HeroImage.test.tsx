// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { HeroImage, heroInitials } from '../HeroImage';

afterEach(cleanup);

describe('heroInitials', () => {
  it.each([
    ['Deadman Danny', 'DD'],
    ['Vyper', 'V'],
    ['nurse harrow the third', 'NH'],
    ['  Mo  &  Krill ', 'MK'],
    ['éclair', 'É'],
  ])('%s -> %s', (name, expected) => {
    expect(heroInitials(name)).toBe(expected);
  });
});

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
    expect(screen.queryByTestId('hero-initials')).toBeNull();
  });

  it('renders an initials tile when the URL is null', () => {
    const { container } = render(
      <HeroImage
        hero={{ name: 'Deadman Danny', iconUrl: null, portraitUrl: null }}
        size="icon"
        className="size-8"
      />,
    );
    const tile = screen.getByTestId('hero-initials');
    expect(tile).toHaveAttribute('role', 'img');
    expect(tile).toHaveAttribute('aria-label', 'Deadman Danny');
    expect(tile).toHaveTextContent('DD');
    expect(tile).toHaveClass('bg-muted', 'text-muted-foreground', 'size-8');
    expect(container.querySelector('img')).toBeNull();
  });

  it('falls back to initials when only the other size has a URL', () => {
    render(
      <HeroImage
        hero={{ name: 'Vyper', iconUrl: '/icon.png', portraitUrl: null }}
        size="portrait"
      />,
    );
    expect(screen.getByTestId('hero-initials')).toHaveTextContent('V');
  });

  it('renders an unknown tile for a missing hero', () => {
    render(<HeroImage hero={undefined} size="icon" />);
    const tile = screen.getByTestId('hero-initials');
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
    const tile = screen.getByTestId('hero-initials');
    expect(tile).toHaveAttribute('aria-hidden', 'true');
    expect(tile).not.toHaveAttribute('role');
  });
});
