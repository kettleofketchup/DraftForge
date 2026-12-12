import { heroes } from 'dotaconstants';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import fixture from '../../../../../../backend/draft/tests/fixtures/configuration_full_state.json';
import {
  HeroDraftSchema,
  HeroDraftWebSocketMessageSchema,
} from '../../schemas';

const root = resolve(import.meta.dirname, '../../../../../..');
const python = process.env.DF_JUST_PYTHON ?? resolve(root, '.venv/bin/python');

it('retains raw config and revision in the DRF fixture and WS envelopes', () => {
  expect(HeroDraftSchema.parse(fixture)).toEqual(fixture);
  for (const raw of [
    null,
    { future: true },
    { ...fixture.draft_config, game_type: 99 },
  ]) {
    const state = { ...fixture, draft_config: raw };
    expect(HeroDraftSchema.parse(state).draft_config).toEqual(raw);
    const initial = HeroDraftWebSocketMessageSchema.parse({
      type: 'initial_state',
      draft_state: state,
    });
    expect(
      initial.type === 'initial_state' && initial.draft_state.draft_config,
    ).toEqual(raw);
  }
  const { draft_config, configuration_revision, ...oldState } = fixture;
  expect(HeroDraftSchema.safeParse(oldState).success).toBe(true);
  expect(
    HeroDraftSchema.parse({ ...fixture, configuration_revision: 'future' })
      .configuration_revision,
  ).toBe('future');
});

it('exports config, selection, owner status and options schemas from Pydantic', async () => {
  const {
    DraftConfigurationSchema,
    PresetSelectionSchema,
    ConfigurationStatusSchema,
    SupportedOptionsSchema,
  } = await import('../schemas.generated');
  expect(DraftConfigurationSchema.parse(fixture.draft_config)).toEqual(
    fixture.draft_config,
  );
  expect(
    DraftConfigurationSchema.safeParse({
      ...fixture.draft_config,
      future: true,
      sequence_source: {
        ...fixture.draft_config.sequence_source,
        future: true,
      },
    }).success,
  ).toBe(true);
  expect(
    DraftConfigurationSchema.safeParse({
      ...fixture.draft_config,
      side_labels: [1, 2],
    }).success,
  ).toBe(false);
  expect(
    PresetSelectionSchema.safeParse({
      schema_version: 1,
      preset_key: 'dota-captains',
      preset_version: '1',
      sequence: [],
    }).success,
  ).toBe(false);
  expect(
    ConfigurationStatusSchema.parse({
      state: 'unconfigured',
      resolved_preset_version: null,
      code: null,
      future: true,
    }).state,
  ).toBe('unconfigured');
  expect(
    SupportedOptionsSchema.parse({
      schema_version: 1,
      game_type: 2,
      availability: 'unavailable',
      catalogs: [],
      presets: [],
      blockers: [],
      current_default: null,
      future: true,
    }).availability,
  ).toBe('unavailable');
});

it('archives every shipped game sorted by unique game_type', async () => {
  const { SHIPPED_ARCHIVE, ShippedArchiveSchema } =
    await import('../archive.generated');
  expect(ShippedArchiveSchema.parse(SHIPPED_ARCHIVE)).toEqual(SHIPPED_ARCHIVE);
  const types = SHIPPED_ARCHIVE.games.map((g) => g.game_type);
  expect(types).toEqual([...new Set(types)].sort((a, b) => a - b));
  for (const game of SHIPPED_ARCHIVE.games) {
    for (const record of [...game.catalogs, ...game.configurations])
      expect(record.game_type).toBe(game.game_type);
    for (const config of game.configurations) {
      const catalog = game.catalogs.find(
        (c) =>
          c.key === config.catalog_key && c.version === config.catalog_version,
      );
      expect(catalog).toBeDefined();
      for (const id of config.eligible_hero_ids)
        expect(catalog!.heroes.some((h) => h.id === id)).toBe(true);
    }
  }
});

it('archives every shipped Dota identity with bundled metadata coverage', async () => {
  const { SHIPPED_ARCHIVE } = await import('../archive.generated');
  const dota = SHIPPED_ARCHIVE.games.find((g) => g.game_type === 1)!;
  expect(dota.current_default).toEqual({
    schema_version: 1,
    preset_key: fixture.draft_config.sequence_source.key,
    preset_version: fixture.draft_config.sequence_source.version,
  });
  expect(dota.configurations).toContainEqual(fixture.draft_config);
  const metadata = heroes as Record<string, { name: string }>;
  for (const catalog of dota.catalogs)
    for (const hero of catalog.heroes)
      expect(metadata[String(hero.id)]?.name).toBe(hero.slug);
});

describe('deterministic common-converter exports', () => {
  it.each(['schema', 'archive'])(
    'checks fresh output and rejects stale %s without writing',
    (kind) => {
      const dir = mkdtempSync(resolve(tmpdir(), 'herodraft-generator-'));
      const out = resolve(dir, 'generated.ts');
      const converter = resolve(
        root,
        'frontend/scripts/zod-from-json-schema.mjs',
      );
      try {
        const input = execFileSync(
          python,
          ['-I', resolve(root, `backend/draft/catalogs/export_${kind}.py`)],
          { encoding: 'utf8' },
        );
        const run = (check: boolean) =>
          spawnSync(
            process.execPath,
            [converter, '--out', out, ...(check ? ['--check'] : [])],
            { input, encoding: 'utf8' },
          );
        const first = run(false);
        expect(first.status, first.stderr).toBe(0);
        const expected = readFileSync(out, 'utf8');
        expect(run(true).status).toBe(0);
        expect(run(false).status).toBe(0);
        expect(readFileSync(out, 'utf8')).toBe(expected);
        writeFileSync(out, '// deliberately stale\n');
        const stale = run(true);
        expect(stale.status).toBe(1);
        expect(stale.stderr).toContain('is stale');
        expect(readFileSync(out, 'utf8')).toBe('// deliberately stale\n');
      } finally {
        rmSync(dir, { recursive: true, force: true });
      }
    },
    20000,
  );
});
