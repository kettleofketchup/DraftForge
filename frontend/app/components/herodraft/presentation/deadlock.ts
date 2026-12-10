import type {
  CatalogRecord,
  DraftConfiguration,
} from '../configuration/schemas.generated';
import type {
  DraftHero,
  DraftSidePresentation,
  HeroDraftPresentation,
} from './types';

const foldSearch = (text: string): string =>
  text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

const side = (
  label: string,
  token: 'side-first' | 'side-second',
): DraftSidePresentation =>
  token === 'side-first'
    ? {
        label,
        textClassName: 'text-side-first',
        surfaceClassName: 'bg-side-first-surface/60',
        borderClassName: 'border-side-first/50',
        ringClassName: 'ring-side-first',
        pickBorderClassName: 'border-side-first/70',
      }
    : {
        label,
        textClassName: 'text-side-second',
        surfaceClassName: 'bg-side-second-surface/60',
        borderClassName: 'border-side-second/50',
        ringClassName: 'ring-side-second',
        pickBorderClassName: 'border-side-second/70',
      };

/** Text-only Deadlock presentation for an accepted snapshot; no hero art ships. */
export function presentationForDeadlock(
  config: DraftConfiguration,
  catalog: CatalogRecord,
): HeroDraftPresentation {
  const eligible = new Set(config.eligible_hero_ids);
  const heroes: DraftHero[] = catalog.heroes
    .filter((hero) => eligible.has(hero.id))
    .map((hero) => ({
      id: hero.id,
      name: hero.name,
      iconUrl: null,
      portraitUrl: null,
      groupId: 'heroes',
    }));
  const heroById = new Map(heroes.map((hero) => [hero.id, hero]));
  const folded = new Map(
    heroes.map((hero) => [hero.id, foldSearch(hero.name)]),
  );
  const [first, second] = config.side_labels;
  return {
    catalog: {
      key: catalog.key,
      heroes,
      groups: [{ id: 'heroes', label: 'Heroes', className: '' }],
      getHero: (id) => heroById.get(id),
      matchesSearch: (id, query) =>
        folded.get(id)?.includes(foldSearch(query)) ?? false,
    },
    sides: {
      radiant: side(first, 'side-first'),
      dire: side(second, 'side-second'),
    },
    rosterDisplayLimit: config.team_size,
    gameType: config.game_type,
  };
}
