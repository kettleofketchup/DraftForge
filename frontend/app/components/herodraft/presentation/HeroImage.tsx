import { useState } from 'react';
import { cn } from '~/lib/utils';
import type { DraftHero } from './types';

export type HeroImageHero = Pick<DraftHero, 'name' | 'iconUrl' | 'portraitUrl'>;

const UNKNOWN_HERO = 'Unknown Hero';

/** Hero art when the presentation has a URL that loads, otherwise a tile with the full hero name. */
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
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  return (
    <span data-testid="hero-visual" className="contents">
      {url && url !== failedUrl ? (
        <img
          src={url}
          alt={decorative ? '' : name}
          onError={() => setFailedUrl(url)}
          className={cn('block object-cover', className)}
        />
      ) : (
        <span
          data-testid="hero-name-tile"
          title={name}
          {...(decorative
            ? { 'aria-hidden': true }
            : { role: 'img', 'aria-label': name })}
          className={cn(
            'flex items-center justify-center overflow-hidden bg-muted p-0.5 text-center text-muted-foreground',
            'text-[10px] font-semibold select-none',
            className,
          )}
        >
          <span className="line-clamp-3 leading-none [overflow-wrap:anywhere]">
            {hero ? hero.name : '?'}
          </span>
        </span>
      )}
    </span>
  );
}
