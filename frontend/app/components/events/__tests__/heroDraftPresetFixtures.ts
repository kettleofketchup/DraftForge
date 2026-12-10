import { fireEvent, screen } from '@testing-library/react';
import type {
  SupportedOptions,
  SupportedPreset,
} from '~/components/herodraft/configuration/schemas.generated';

const DIGEST = 'a'.repeat(64);

function preset(
  key: string,
  catalog: string,
  teamSize: number,
  actions: number,
  competition: string,
): SupportedPreset {
  return {
    key,
    version: '1',
    catalog_key: catalog,
    catalog_version: '1',
    sequence_digest: DIGEST,
    team_size: teamSize,
    action_count: actions,
    provenance: [
      {
        id: `${key}-source`,
        order_key: `${key}-order`,
        order_version: '1',
        competition,
        season: 'Season 3',
        stage: 'Playoffs',
        rulebook_version: '1',
        source_url: 'https://example.invalid/rules',
        section: '5.5.3',
        retrieved_at: '2026-12-10',
        source_digest: DIGEST,
        limitations: [],
        verified: true,
      },
    ],
    side_labels: ['Side A', 'Side B'],
    eligible_count: 42,
    eligibility_mode: 'current_pool',
  };
}

function catalog(key: string, gameType: number) {
  return {
    key,
    version: '1',
    game_type: gameType,
    digest: DIGEST,
    build: '6899',
    source_url: 'https://example.invalid/catalog',
    retrieved_at: '2026-12-10',
    source_digest: DIGEST,
    eligibility_policy: 'released',
    data_terms: 'terms',
    asset_terms: 'none',
    catalog_verified: true,
    eligibility_verified: true,
    terms_verified: true,
    heroes: [{ id: 1, slug: 'hero', name: 'Hero' }],
  };
}

export const DOTA_OPTIONS: SupportedOptions = {
  schema_version: 1,
  game_type: 1,
  availability: 'supported',
  blockers: [],
  catalogs: [catalog('dota', 1)],
  presets: [preset('dota-captains', 'dota', 5, 22, 'Dota baseline')],
  current_default: {
    schema_version: 1,
    preset_key: 'dota-captains',
    preset_version: '1',
  },
};

export const DEADLOCK_OPTIONS: SupportedOptions = {
  schema_version: 1,
  game_type: 2,
  availability: 'supported',
  blockers: [],
  catalogs: [catalog('deadlock', 2)],
  presets: [
    preset('deadlock-16', 'deadlock', 6, 16, 'College Deadlock Groups'),
    preset('deadlock-18', 'deadlock', 6, 18, 'College Deadlock Playoffs'),
  ],
  current_default: null,
};

export const optionsFor = async (gameType: number) =>
  gameType === 2 ? DEADLOCK_OPTIONS : DOTA_OPTIONS;

export const selection = (key: string) => ({
  schema_version: 1,
  preset_key: key,
  preset_version: '1',
});

export const DEADLOCK_REQUIRED_DETAIL =
  'Choose a Deadlock hero-draft preset before enabling auto-create.';

function pointerOpen(el: HTMLElement) {
  fireEvent.pointerDown(el, {
    button: 0,
    ctrlKey: false,
    pointerType: 'mouse',
  });
}

/** Picks a preset whose option label matches `label`. */
export async function pickPreset(label: RegExp) {
  pointerOpen(await screen.findByTestId('hero-draft-preset-select'));
  fireEvent.click(await screen.findByRole('option', { name: label }));
}

/** Switches the game through the user-facing GameTypeField select. */
export async function pickGame(testId: string, gameType: number) {
  pointerOpen(await screen.findByTestId(testId));
  fireEvent.click(await screen.findByTestId(`${testId}-option-${gameType}`));
}
