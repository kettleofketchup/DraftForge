import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import {
  SHIPPED_ARCHIVE,
  type ArchiveGame,
  type CatalogRecord,
  type DraftConfiguration,
  type SequenceStep,
  type ShippedArchive,
} from '../archive.generated';
import {
  archiveGame,
  canonicalDigest,
  evaluateCompatibility,
} from '../compatibility';

const dota = archiveGame(1)!;
const config = dota.configurations[0];

const withGames = (...games: ArchiveGame[]): ShippedArchive => ({
  ...SHIPPED_ARCHIVE,
  games,
});

const steps = (compact: string): SequenceStep[] =>
  compact.split(' ').map((s) => ({
    team: s[0] === 'F' ? 'first' : 'second',
    action: s[1] === 'p' ? 'pick' : 'ban',
  }));

const deadlockHeroes = Array.from({ length: 20 }, (_, i) => ({
  id: i + 1,
  slug: `test_hero_${i + 1}`,
  name: `Test Hero ${i + 1}`,
}));
const deadlockCatalog: CatalogRecord = {
  ...dota.catalogs[0],
  key: 'deadlock',
  version: '1',
  game_type: 2,
  digest: canonicalDigest(deadlockHeroes),
  heroes: deadlockHeroes,
};
const deadlockSequence = steps(
  'Fb Sb Fp Sp Sp Fp Fp Sp Sb Fb Sp Fp Fp Sp Sp Fp',
);
const deadlockEligible = deadlockHeroes.map((h) => h.id);
const deadlockConfig: DraftConfiguration = {
  schema_version: 1,
  game_type: 2,
  catalog_key: 'deadlock',
  catalog_version: '1',
  catalog_digest: deadlockCatalog.digest,
  pool_digest: canonicalDigest(deadlockEligible),
  eligible_hero_ids: deadlockEligible,
  sequence_source: { kind: 'preset', key: 'test-deadlock-16', version: '1' },
  sequence_digest: canonicalDigest(deadlockSequence),
  team_size: 6,
  sequence: deadlockSequence,
  provenance_ids: ['test-provenance'],
  side_labels: ['Side A', 'Side B'],
};
const deadlock: ArchiveGame = {
  game_type: 2,
  current_default: null,
  catalogs: [deadlockCatalog],
  configurations: [deadlockConfig],
};
const withDeadlock = withGames(dota, deadlock);

describe('canonical digest', () => {
  it.each([
    '',
    'abc',
    'a'.repeat(1000),
    'é英雄',
    [1, 2],
    [{ team: 'first', action: 'ban' }],
  ])('matches SHA-256 for %j', (value) => {
    const canonical = JSON.stringify(value, (_key, child) =>
      child && typeof child === 'object' && !Array.isArray(child)
        ? Object.fromEntries(
            Object.entries(child).sort(([a], [b]) => (a < b ? -1 : 1)),
          )
        : child,
    );
    expect(canonicalDigest(value)).toBe(
      createHash('sha256').update(canonical).digest('hex'),
    );
  });
});

describe('compatibility', () => {
  it('accepts the explicit archived Dota snapshot and ignores future response extras', () => {
    expect(evaluateCompatibility(config, 1, 1, 1)).toEqual({
      status: 'supported',
      config,
    });
    expect(
      evaluateCompatibility(
        {
          ...config,
          future: true,
          sequence_source: { ...config.sequence_source, future: true },
        },
        1,
        1,
        1,
      ).status,
    ).toBe('supported');
  });
  it.each([
    undefined,
    null,
    {},
    { ...config, schema_version: 2 },
    { ...config, game_type: 2 },
    { ...config, game_type: 99 },
    { ...config, catalog_key: 'unknown' },
    { ...config, catalog_version: '2' },
    { ...config, catalog_digest: '0'.repeat(64) },
    { ...config, pool_digest: '0'.repeat(64) },
    { ...config, sequence_digest: '0'.repeat(64) },
    { ...config, eligible_hero_ids: [1] },
    { ...config, eligible_hero_ids: [true] },
    { ...config, eligible_hero_ids: [...config.eligible_hero_ids].reverse() },
    { ...config, team_size: 6 },
    {
      ...config,
      sequence_source: { ...config.sequence_source, key: 'unknown' },
    },
    {
      ...config,
      sequence_source: { ...config.sequence_source, version: '99' },
    },
    { ...config, side_labels: ['wrong', 'labels'] },
    { ...config, provenance_ids: ['unknown'] },
  ])('rejects unsupported or inconsistent identity %j', (raw) => {
    expect(evaluateCompatibility(raw, 1, 1, 1).status).toBe('unsupported');
  });
  it.each([
    undefined,
    null,
    true,
    '1',
    0,
    -1,
    1.5,
    Infinity,
    Number.MAX_SAFE_INTEGER + 1,
  ])('rejects revision %j', (revision) => {
    expect(evaluateCompatibility(config, revision, 1, 1).status).toBe(
      'unsupported',
    );
  });
  it('accepts every archived version of a bumped Dota lineage', () => {
    const v1 = dota.catalogs[0];
    const heroes = [
      ...v1.heroes.filter((h) => h.id !== 1),
      { id: 200, slug: 'synthetic_hero', name: 'Synthetic' },
    ];
    const eligible = [
      ...config.eligible_hero_ids.filter((id) => id !== 1),
      200,
    ];
    const v2 = {
      ...config,
      catalog_version: '2',
      catalog_digest: canonicalDigest(heroes),
      pool_digest: canonicalDigest(eligible),
      eligible_hero_ids: eligible,
      sequence_source: { ...config.sequence_source, version: '2' },
    };
    const v2Catalog = {
      ...v1,
      version: '2',
      digest: v2.catalog_digest,
      heroes,
    };
    const bumped = {
      ...dota,
      catalogs: [v1, v2Catalog],
      configurations: [config, v2],
    };
    const archive = withGames(bumped);
    expect(evaluateCompatibility(config, 1, 1, 1, archive).status).toBe(
      'supported',
    );
    expect(evaluateCompatibility(v2, 1, 1, 1, archive).status).toBe(
      'supported',
    );
    expect(evaluateCompatibility(v2, 1, 1, 1).status).toBe('unsupported');

    const tampered = withGames({
      ...bumped,
      catalogs: [v1, { ...v2Catalog, heroes: v1.heroes }],
    });
    expect(evaluateCompatibility(v2, 1, 1, 1, tampered).status).toBe(
      'unsupported',
    );

    const reusedHeroes = heroes.map((h) =>
      h.id === 2 ? { ...h, slug: 'reused_id' } : h,
    );
    const reusedConfig = {
      ...v2,
      catalog_digest: canonicalDigest(reusedHeroes),
    };
    const reused = withGames({
      ...bumped,
      catalogs: [
        v1,
        {
          ...v2Catalog,
          digest: reusedConfig.catalog_digest,
          heroes: reusedHeroes,
        },
      ],
      configurations: [config, reusedConfig],
    });
    expect(evaluateCompatibility(reusedConfig, 1, 1, 1, reused).status).toBe(
      'unsupported',
    );
  });
  it('rejects explicit Deadlock with a colliding ID 1', () => {
    const colliding: DraftConfiguration = {
      ...config,
      game_type: 2,
      catalog_key: 'deadlock',
      eligible_hero_ids: [1],
      pool_digest: canonicalDigest([1]),
    };
    expect(evaluateCompatibility(colliding, 1, 1, 1)).toEqual({
      status: 'unsupported',
      reason: 'unknown_configuration',
    });
    expect(evaluateCompatibility(colliding, 1, 1, 1, withGames(dota))).toEqual({
      status: 'unsupported',
      reason: 'unsupported_game',
    });
  });
  it('returns unsupported_game when the game is absent from the archive', () => {
    expect(
      evaluateCompatibility(deadlockConfig, 1, 1, 1, withGames(dota)),
    ).toEqual({
      status: 'unsupported',
      reason: 'unsupported_game',
    });
    expect(evaluateCompatibility(config, 1, 1, 1, withGames(deadlock))).toEqual(
      { status: 'unsupported', reason: 'unsupported_game' },
    );
  });
  it('accepts every shipped Deadlock configuration', () => {
    const shipped = archiveGame(2)?.configurations ?? [];
    expect(shipped.map((c) => c.sequence_source.key)).toEqual([
      'deadlock-16',
      'deadlock-18',
    ]);
    for (const c of shipped) {
      expect(evaluateCompatibility(c, 1, 1, 1)).toEqual({
        status: 'supported',
        config: c,
      });
    }
  });
  it('accepts a Deadlock configuration present in a test archive game', () => {
    expect(archiveGame(2, withDeadlock)).toBe(deadlock);
    expect(
      evaluateCompatibility(deadlockConfig, 1, 1, 1, withDeadlock),
    ).toEqual({ status: 'supported', config: deadlockConfig });
    expect(evaluateCompatibility(config, 1, 1, 1, withDeadlock).status).toBe(
      'supported',
    );
  });
  it('rejects an edited Deadlock configuration as unknown_configuration', () => {
    const edited = deadlockConfig.sequence.map((s, i) =>
      i === 0 ? { ...s, team: 'second' as const } : s,
    );
    for (const raw of [
      { ...deadlockConfig, side_labels: ['Radiant', 'Dire'] },
      {
        ...deadlockConfig,
        sequence: edited,
        sequence_digest: canonicalDigest(edited),
      },
    ])
      expect(evaluateCompatibility(raw, 1, 1, 1, withDeadlock)).toEqual({
        status: 'unsupported',
        reason: 'unknown_configuration',
      });
  });
  it('scopes lineage checks to the same game', () => {
    const collidingDota: ArchiveGame = {
      ...dota,
      catalogs: [
        ...dota.catalogs,
        {
          ...dota.catalogs[0],
          key: 'deadlock',
          heroes: dota.catalogs[0].heroes.slice(0, 20),
        },
      ],
    };
    expect(
      evaluateCompatibility(
        deadlockConfig,
        1,
        1,
        1,
        withGames(collidingDota, deadlock),
      ).status,
    ).toBe('supported');
    const collidingDeadlock: ArchiveGame = {
      ...deadlock,
      catalogs: [
        { ...deadlockCatalog, version: '0', heroes: dota.catalogs[0].heroes },
        deadlockCatalog,
      ],
    };
    expect(
      evaluateCompatibility(
        deadlockConfig,
        1,
        1,
        1,
        withGames(dota, collidingDeadlock),
      ),
    ).toEqual({ status: 'unsupported', reason: 'catalog_lineage_mismatch' });
  });
  it('rejects mismatching draft IDs', () => {
    expect(evaluateCompatibility(config, 1, 1, 2).status).toBe('unsupported');
  });
});
