import { describe, expect, it } from 'vitest';
import { evaluateCompatibility } from '../../configuration/compatibility';
import { presentationForDeadlock } from '../deadlock';
import {
  DEADLOCK_TEST_ARCHIVE,
  DEADLOCK_TEST_CATALOG,
  DEADLOCK_TEST_CONFIG,
} from './fixtures';

const presentation = presentationForDeadlock(
  DEADLOCK_TEST_CONFIG,
  DEADLOCK_TEST_CATALOG,
);
const idOf = (name: string) =>
  DEADLOCK_TEST_CATALOG.heroes.find((hero) => hero.name === name)!.id;

describe('presentationForDeadlock', () => {
  it('uses a fixture the shipped gate would accept', () => {
    expect(
      evaluateCompatibility(
        DEADLOCK_TEST_CONFIG,
        1,
        1,
        1,
        DEADLOCK_TEST_ARCHIVE,
      ).status,
    ).toBe('supported');
  });

  it('builds text-only heroes from the catalog limited to the eligible pool', () => {
    const { catalog, gameType } = presentation;
    expect(gameType).toBe(2);
    expect(catalog.key).toBe('deadlock');
    expect(catalog.heroes.map((hero) => hero.id)).toEqual(
      DEADLOCK_TEST_CONFIG.eligible_hero_ids,
    );
    expect(catalog.getHero(idOf('Nurse Harrow'))).toEqual({
      id: idOf('Nurse Harrow'),
      name: 'Nurse Harrow',
      iconUrl: null,
      portraitUrl: null,
      groupId: 'heroes',
    });
    expect(
      catalog.heroes.every(
        (hero) => hero.iconUrl === null && hero.portraitUrl === null,
      ),
    ).toBe(true);
    expect(catalog.heroes.some((hero) => hero.name === 'Excluded Hero')).toBe(
      false,
    );
    expect(catalog.groups).toEqual([
      { id: 'heroes', label: 'Heroes', className: '' },
    ]);
  });

  it('labels sides from the configuration with neutral side tokens', () => {
    const { sides, rosterDisplayLimit } = presentation;
    expect(sides.radiant.label).toBe('Side A');
    expect(sides.dire.label).toBe('Side B');
    expect(sides.radiant.textClassName).toBe('text-side-first');
    expect(sides.dire.textClassName).toBe('text-side-second');
    expect(
      JSON.stringify([Object.values(sides.radiant), Object.values(sides.dire)]),
    ).not.toMatch(/radiant|dire/);
    expect(rosterDisplayLimit).toBe(6);
  });

  it('searches names by case- and diacritic-insensitive substring', () => {
    const { matchesSearch } = presentation.catalog;
    expect(matchesSearch(idOf('Nurse Harrow'), 'harr')).toBe(true);
    expect(matchesSearch(idOf('Nurse Harrow'), 'HARROW')).toBe(true);
    expect(matchesSearch(idOf('Éclair Ward'), 'eclair')).toBe(true);
    expect(matchesSearch(idOf('Deadman Danny'), 'éclair')).toBe(false);
    expect(matchesSearch(idOf('Excluded Hero'), 'excluded')).toBe(false);
    expect(matchesSearch(9999, '')).toBe(false);
  });
});
