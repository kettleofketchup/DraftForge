import { describe, expect, it } from 'vitest';
import { heroes, heroMatchesSearch } from '~/lib/dota/heroes';
import { DOTA_PRESENTATION } from '..';

describe('Dota presentation', () => {
  it('dota_retains_catalog_order_groups_assets_and_aliases', () => {
    const { catalog, sides, rosterDisplayLimit } = DOTA_PRESENTATION;
    expect(catalog.heroes).toEqual(
      Object.values(heroes).map((hero) => ({
        id: hero.id,
        name: hero.localized_name,
        iconUrl: `https://cdn.cloudflare.steamstatic.com${hero.icon}`,
        portraitUrl: `https://cdn.cloudflare.steamstatic.com${hero.img}`,
        groupId: hero.primary_attr,
      })),
    );
    expect(catalog.groups).toEqual([
      { id: 'str', label: 'Strength', className: 'bg-attr-str/20' },
      { id: 'agi', label: 'Agility', className: 'bg-attr-agi/20' },
      { id: 'int', label: 'Intelligence', className: 'bg-attr-int/20' },
      { id: 'all', label: 'Universal', className: 'bg-attr-all/20' },
    ]);
    expect(catalog.getHero(1)?.name).toBe('Anti-Mage');
    for (const query of ['mAgInA', 'antimage', '']) {
      expect(catalog.matchesSearch(1, query)).toBe(true);
    }
    for (const id of [1, 2, 999999]) {
      expect(catalog.getHero(id)).toEqual(
        catalog.heroes.find((hero) => hero.id === id),
      );
      for (const query of ['', 'magina', 'axe', 'not-a-hero']) {
        expect(catalog.matchesSearch(id, query)).toBe(
          heroMatchesSearch(id, query),
        );
      }
    }
    expect(catalog.getHero(999999)).toBeUndefined();
    expect(sides).toEqual({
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
    });
    expect(rosterDisplayLimit).toBe(5);
  });
});
