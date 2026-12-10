import { cn } from '~/lib/utils';
import type { DraftHero } from './types';

export type HeroImageHero = Pick<DraftHero, 'name' | 'iconUrl' | 'portraitUrl'>;

const UNKNOWN_HERO = 'Unknown Hero';

export function heroInitials(name: string): string {
  return name
    .split(/\s+/)
    .filter((word) => /[\p{L}\p{N}]/u.test(word))
    .slice(0, 2)
    .map((word) => [...word][0].toLocaleUpperCase())
    .join('');
}

/** Hero art when the presentation has a URL, otherwise a token-coloured initials tile. */
export function HeroImage({
  hero,
  size,
  className,
  decorative = false,
}: {
  hero: HeroImageHero | undefined;
  size: 'icon' | 'portrait';
  className?: string;
  decorative?: boolean;
}) {
  const url = size === 'icon' ? hero?.iconUrl : hero?.portraitUrl;
  const name = hero?.name ?? UNKNOWN_HERO;
  return (
    <span data-testid="hero-visual" className="contents">
      {url ? (
        <img
          src={url}
          alt={decorative ? '' : name}
          className={cn('block object-cover', className)}
        />
      ) : (
        <span
          data-testid="hero-initials"
          {...(decorative
            ? { 'aria-hidden': true }
            : { role: 'img', 'aria-label': name })}
          className={cn(
            'flex items-center justify-center overflow-hidden bg-muted text-muted-foreground',
            'text-[10px] font-semibold leading-none select-none',
            className,
          )}
        >
          {(hero && heroInitials(hero.name)) || '?'}
        </span>
      )}
    </span>
  );
}
