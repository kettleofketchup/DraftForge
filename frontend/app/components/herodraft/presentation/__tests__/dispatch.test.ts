import { describe, expect, it } from 'vitest';
import { presentationForConfiguration } from '..';
import { ACCEPTED_DOTA_CONFIG } from '../../__tests__/supportedDraft';
import { SHIPPED_ARCHIVE } from '../../configuration/archive.generated';
import { DEADLOCK_TEST_ARCHIVE, DEADLOCK_TEST_CONFIG } from './fixtures';

describe('presentationForConfiguration', () => {
  it('dispatches Dota to the Dota adapter', () => {
    const presentation = presentationForConfiguration(ACCEPTED_DOTA_CONFIG);
    expect(presentation?.gameType).toBe(1);
    expect(presentation?.sides.radiant.label).toBe('Radiant');
  });

  it('dispatches a Deadlock configuration whose catalog ships', () => {
    const presentation = presentationForConfiguration(
      DEADLOCK_TEST_CONFIG,
      DEADLOCK_TEST_ARCHIVE,
    );
    expect(presentation?.gameType).toBe(2);
    expect(presentation?.catalog.heroes).toHaveLength(
      DEADLOCK_TEST_CONFIG.eligible_hero_ids.length,
    );
  });

  it('returns null for an unknown catalog key', () => {
    expect(
      presentationForConfiguration(
        { ...DEADLOCK_TEST_CONFIG, catalog_key: 'other' },
        DEADLOCK_TEST_ARCHIVE,
      ),
    ).toBeNull();
    expect(
      presentationForConfiguration({
        ...ACCEPTED_DOTA_CONFIG,
        catalog_key: 'other',
      }),
    ).toBeNull();
  });

  it('returns null when the Deadlock catalog is absent from the archive', () => {
    const withoutDeadlock = {
      ...SHIPPED_ARCHIVE,
      games: SHIPPED_ARCHIVE.games.filter((game) => game.game_type === 1),
    };
    expect(
      presentationForConfiguration(DEADLOCK_TEST_CONFIG, withoutDeadlock),
    ).toBeNull();
    expect(
      presentationForConfiguration(
        { ...DEADLOCK_TEST_CONFIG, catalog_version: '99' },
        DEADLOCK_TEST_ARCHIVE,
      ),
    ).toBeNull();
  });
});
