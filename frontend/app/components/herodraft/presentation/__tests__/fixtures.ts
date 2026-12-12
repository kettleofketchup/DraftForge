import {
  SHIPPED_ARCHIVE,
  type CatalogRecord,
  type DraftConfiguration,
  type ShippedArchive,
} from '../../configuration/archive.generated';
import { canonicalDigest } from '../../configuration/digest';
import { presentationForDeadlock } from '../deadlock';
import type { HeroDraftPresentation } from '../types';

export const DEADLOCK_ASSET_BASE =
  'https://assets-bucket.deadlock-api.com/assets-api-res/images/heroes';

const heroes = [
  {
    id: 1,
    name: 'Synthetic One',
    iconUrl: '/synthetic-one-icon.png',
    portraitUrl: '/synthetic-one-portrait.png',
    groupId: 'test-group',
  },
  {
    id: 9001,
    name: 'Synthetic Other',
    iconUrl: '/synthetic-other-icon.png',
    portraitUrl: '/synthetic-other-portrait.png',
    groupId: 'test-group',
  },
];

const neutralSide = {
  textClassName: 'text-muted-foreground',
  surfaceClassName: 'bg-muted',
  borderClassName: 'border-border',
  ringClassName: 'ring-border',
  pickBorderClassName: 'border-border',
};

export const SYNTHETIC_PRESENTATION: HeroDraftPresentation = {
  catalog: {
    key: 'synthetic-v1',
    heroes,
    groups: [{ id: 'test-group', label: 'Test Group', className: 'bg-muted' }],
    getHero: (id) => heroes.find((hero) => hero.id === id),
    matchesSearch: (id, query) => {
      const hero = heroes.find((candidate) => candidate.id === id);
      return !!hero && hero.name.toLowerCase().includes(query.toLowerCase());
    },
  },
  sides: {
    radiant: { ...neutralSide, label: 'Team A' },
    dire: { ...neutralSide, label: 'Team B' },
  },
  rosterDisplayLimit: 6,
  gameType: 1,
};

const deadlockSteps = 'Fb Sb Fp Sp Sp Fp Fp Sp Sb Fb Sp Fp Fp Sp Sp Fp'
  .split(' ')
  .map((s) => ({
    team: s[0] === 'F' ? ('first' as const) : ('second' as const),
    action: s[1] === 'p' ? ('pick' as const) : ('ban' as const),
  }));
const deadlockHeroRecords = [
  'Nurse Harrow',
  'Deadman Danny',
  'Vyper',
  'Éclair Ward',
  ...Array.from({ length: 12 }, (_, i) => `Filler Hero ${i + 5}`),
  'Excluded Hero',
].map((name, i) => ({
  id: i + 1,
  slug: `test_hero_${i + 1}`,
  name,
}));
const deadlockEligible = deadlockHeroRecords
  .filter((hero) => hero.name !== 'Excluded Hero')
  .map((hero) => hero.id);

export const DEADLOCK_TEST_CATALOG: CatalogRecord = {
  key: 'deadlock',
  version: '1',
  game_type: 2,
  digest: canonicalDigest(deadlockHeroRecords),
  build: 'test-build',
  source_url: 'https://example.invalid/catalog',
  retrieved_at: '2026-12-10',
  source_digest: '0'.repeat(64),
  eligibility_policy: 'test',
  data_terms: 'test',
  asset_terms: 'test',
  catalog_verified: true,
  eligibility_verified: true,
  terms_verified: true,
  heroes: deadlockHeroRecords,
};

export const DEADLOCK_TEST_CONFIG: DraftConfiguration = {
  schema_version: 1,
  game_type: 2,
  catalog_key: 'deadlock',
  catalog_version: '1',
  catalog_digest: DEADLOCK_TEST_CATALOG.digest,
  pool_digest: canonicalDigest(deadlockEligible),
  eligible_hero_ids: deadlockEligible,
  sequence_source: { kind: 'preset', key: 'test-deadlock-16', version: '1' },
  sequence_digest: canonicalDigest(deadlockSteps),
  team_size: 6,
  sequence: deadlockSteps,
  provenance_ids: ['test-provenance'],
  side_labels: ['Side A', 'Side B'],
};

export const DEADLOCK_TEST_ARCHIVE: ShippedArchive = {
  ...SHIPPED_ARCHIVE,
  games: [
    ...SHIPPED_ARCHIVE.games.filter((game) => game.game_type === 1),
    {
      game_type: 2,
      current_default: null,
      catalogs: [DEADLOCK_TEST_CATALOG],
      configurations: [DEADLOCK_TEST_CONFIG],
    },
  ],
};

export const DEADLOCK_PRESENTATION: HeroDraftPresentation =
  presentationForDeadlock(DEADLOCK_TEST_CONFIG, DEADLOCK_TEST_CATALOG);
