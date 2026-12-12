import type {
  CatalogRecord,
  DraftConfiguration,
} from '../configuration/schemas.generated';
import type {
  DraftHero,
  DraftSidePresentation,
  HeroDraftPresentation,
} from './types';

const DEADLOCK_ASSET_BASE =
  'https://assets-bucket.deadlock-api.com/assets-api-res/images/heroes';

/** deadlock-api file stems that differ from the catalog slug. */
const ASSET_STEM_BY_SLUG: Readonly<Record<string, string>> = {
  atlas: 'bull',
  dynamo: 'sumo',
  forge: 'engineer',
  ghost: 'spectre',
  krill: 'digger',
  orion: 'archer',
  viper: 'kali',
};

export function deadlockHeroImageUrls(
  slug: string,
): Pick<DraftHero, 'iconUrl' | 'portraitUrl'> {
  const stem = ASSET_STEM_BY_SLUG[slug] ?? slug;
  return {
    iconUrl: `${DEADLOCK_ASSET_BASE}/${stem}_sm.webp`,
    portraitUrl: `${DEADLOCK_ASSET_BASE}/${stem}_card.webp`,
  };
}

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

/** Deadlock presentation for an accepted snapshot, with portraits hotlinked from deadlock-api. */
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
      ...deadlockHeroImageUrls(hero.slug),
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
