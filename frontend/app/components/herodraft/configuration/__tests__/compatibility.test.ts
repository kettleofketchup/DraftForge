import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import { SHIPPED_DOTA_ARCHIVE } from '../archive.generated';
import { canonicalDigest, evaluateCompatibility } from '../compatibility';

const config = SHIPPED_DOTA_ARCHIVE.configurations[0];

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
    const v1 = SHIPPED_DOTA_ARCHIVE.catalogs[0];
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
    const archive = {
      ...SHIPPED_DOTA_ARCHIVE,
      catalogs: [v1, v2Catalog],
      configurations: [config, v2],
    };
    expect(evaluateCompatibility(config, 1, 1, 1, archive).status).toBe(
      'supported',
    );
    expect(evaluateCompatibility(v2, 1, 1, 1, archive).status).toBe(
      'supported',
    );
    expect(evaluateCompatibility(v2, 1, 1, 1).status).toBe('unsupported');

    const tampered = {
      ...archive,
      catalogs: [v1, { ...v2Catalog, heroes: v1.heroes }],
    };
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
    const reused = {
      ...archive,
      catalogs: [
        v1,
        {
          ...v2Catalog,
          digest: reusedConfig.catalog_digest,
          heroes: reusedHeroes,
        },
      ],
      configurations: [config, reusedConfig],
    };
    expect(evaluateCompatibility(reusedConfig, 1, 1, 1, reused).status).toBe(
      'unsupported',
    );
  });
  it('rejects explicit Deadlock with a colliding ID 1', () => {
    expect(
      evaluateCompatibility(
        {
          ...config,
          game_type: 2,
          catalog_key: 'deadlock',
          eligible_hero_ids: [1],
          pool_digest: canonicalDigest([1]),
        },
        1,
        1,
        1,
      ),
    ).toMatchObject({ status: 'unsupported' });
  });
  it('rejects mismatching draft IDs', () => {
    expect(evaluateCompatibility(config, 1, 1, 2).status).toBe('unsupported');
  });
});
