import { heroes, heroMatchesSearch } from '~/lib/dota/heroes';
import type { DraftConfiguration } from '../configuration/schemas.generated';
import type { DraftHero, HeroDraftPresentation } from './types';

const dotaHeroes: readonly DraftHero[] = Object.values(heroes).map((hero) => ({
  id: hero.id,
  name: hero.localized_name,
  iconUrl: `https://cdn.cloudflare.steamstatic.com${hero.icon}`,
  portraitUrl: `https://cdn.cloudflare.steamstatic.com${hero.img}`,
  groupId: hero.primary_attr,
}));
const heroById = new Map(dotaHeroes.map((hero) => [hero.id, hero]));

export const DOTA_PRESENTATION: HeroDraftPresentation = {
  catalog: {
    key: 'dota',
    heroes: dotaHeroes,
    groups: [
      { id: 'str', label: 'Strength', className: 'bg-attr-str/20' },
      { id: 'agi', label: 'Agility', className: 'bg-attr-agi/20' },
      { id: 'int', label: 'Intelligence', className: 'bg-attr-int/20' },
      { id: 'all', label: 'Universal', className: 'bg-attr-all/20' },
    ],
    getHero: (id) => heroById.get(id),
    matchesSearch: heroMatchesSearch,
  },
  sides: {
    radiant: {
      label: 'Radiant',
      textClassName: 'text-radiant',
      surfaceClassName: 'bg-radiant-surface/60',
      borderClassName: 'border-radiant/50',
      ringClassName: 'ring-radiant',
      pickBorderClassName: 'border-radiant/70',
    },
    dire: {
      label: 'Dire',
      textClassName: 'text-dire',
      surfaceClassName: 'bg-dire-surface/60',
      borderClassName: 'border-dire/50',
      ringClassName: 'ring-dire',
      pickBorderClassName: 'border-dire/70',
    },
  },
  rosterDisplayLimit: 5,
  gameType: 1,
};

/** Dota presentation limited to an accepted snapshot's eligible pool; history lookups keep every hero. */
export function presentationForDota(
  config: DraftConfiguration,
): HeroDraftPresentation | null {
  if (config.game_type !== 1 || config.catalog_key !== 'dota') return null;
  const eligible = new Set(config.eligible_hero_ids);
  return {
    ...DOTA_PRESENTATION,
    catalog: {
      ...DOTA_PRESENTATION.catalog,
      heroes: dotaHeroes.filter((hero) => eligible.has(hero.id)),
    },
  };
}
