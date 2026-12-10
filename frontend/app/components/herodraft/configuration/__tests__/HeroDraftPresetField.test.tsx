// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { useForm, type UseFormReturn } from 'react-hook-form';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { Form } from '~/components/ui/form';
import { getHeroDraftOptions } from '../../api';
import { HeroDraftPresetField } from '../HeroDraftPresetField';
import { presetOptionLabel } from '../presetLabels';
import type {
  ConfigurationStatus,
  ProvenanceRecord,
  SupportedOptions,
  SupportedPreset,
} from '../schemas.generated';

vi.mock('../../api', () => ({ getHeroDraftOptions: vi.fn() }));

const mockedOptions = vi.mocked(getHeroDraftOptions);

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

const DIGEST = 'a'.repeat(64);

function provenance(
  id: string,
  competition: string,
  season: string,
  stage: string,
  limitations: string[],
): ProvenanceRecord {
  return {
    id,
    order_key: 'order',
    order_version: '1',
    competition,
    season,
    stage,
    rulebook_version: '1.0.0',
    source_url: `https://example.invalid/${id}`,
    section: '5.5.3',
    retrieved_at: '2026-12-10',
    source_digest:
      '3889967157cea7d7aa70741c3afd29c1d36fd99b701294af167e7933df5c9cfa',
    limitations,
    verified: true,
  };
}

function preset(
  key: string,
  actions: number,
  records: ProvenanceRecord[],
  teamSize = 6,
): SupportedPreset {
  return {
    key,
    version: '1',
    catalog_key: 'deadlock',
    catalog_version: '1',
    sequence_digest: DIGEST,
    team_size: teamSize,
    action_count: actions,
    provenance: records,
    side_labels: ['Side A', 'Side B'],
    eligible_count: 42,
    eligibility_mode: 'current_pool',
  };
}

const DL16 = preset('deadlock-16', 16, [
  provenance('dcs-groups', 'College Deadlock DCS', 'Season 3', 'Group stage', [
    'No publisher endorsement; no pinned organizer-approved hero pool.',
  ]),
  provenance('apl-1', 'Asia Pacific Pro League', 'Season 1', 'Ordinary order', [
    'Secondary mirror of the organizer PDF.',
  ]),
  provenance('apl-2', 'Asia Pacific Pro League', 'Season 2', 'Ordinary order', [
    'Secondary mirror of the organizer PDF.',
  ]),
]);
const DL18 = preset('deadlock-18', 18, [
  provenance('dcs-playoffs', 'College Deadlock DCS', 'Season 3', 'Playoffs', [
    'Organizer may modify rules at any time.',
    'Hero pool is the current released pool, not the pool at play time.',
  ]),
]);

const DEADLOCK_OPTIONS: SupportedOptions = {
  schema_version: 1,
  game_type: 2,
  availability: 'supported',
  blockers: [
    {
      game_type: 2,
      code: 'deadlock_top_event_coverage_incomplete',
      detail: 'Night Shift publishes no quotable draft sequence.',
      kind: 'coverage',
    },
    {
      game_type: 2,
      code: 'deadlock_hero_art_unavailable',
      detail: 'No hero images are shipped; the roster is text-only.',
      kind: 'coverage',
    },
  ],
  catalogs: [
    {
      key: 'deadlock',
      version: '1',
      game_type: 2,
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
      heroes: [{ id: 1, slug: 'inferno', name: 'Infernus' }],
    },
  ],
  presets: [DL16, DL18],
  current_default: null,
};

const DOTA_PRESET: SupportedPreset = {
  ...preset(
    'dota-captains',
    22,
    [
      {
        ...provenance(
          'dota-base',
          'DraftForge Dota baseline',
          'Any',
          'Ordinary',
          ['Compatibility baseline only.'],
        ),
        rulebook_version: 'Repository baseline b5b843a98',
        source_url: 'repository:backend/draft/rules/dota.py@b5b843a98',
      },
    ],
    5,
  ),
  catalog_key: 'dota',
  side_labels: ['Radiant', 'Dire'],
};

const DOTA_OPTIONS: SupportedOptions = {
  ...DEADLOCK_OPTIONS,
  game_type: 1,
  blockers: [],
  catalogs: [{ ...DEADLOCK_OPTIONS.catalogs[0]!, key: 'dota', game_type: 1 }],
  presets: [DOTA_PRESET],
  current_default: {
    schema_version: 1,
    preset_key: 'dota-captains',
    preset_version: '1',
  },
};

const UNAVAILABLE: SupportedOptions = {
  ...DEADLOCK_OPTIONS,
  availability: 'unavailable',
  blockers: [
    {
      game_type: 2,
      code: 'deadlock_catalog_unverified',
      detail: 'The Deadlock hero catalog is not verified.',
      kind: 'release',
    },
  ],
  catalogs: [],
  presets: [],
};

type Values = { hero_draft_config: unknown };
let form: UseFormReturn<Values>;

interface HarnessProps {
  initial?: unknown;
  gameType?: number;
  status?: ConfigurationStatus | null;
  peoplePerTeam?: number;
  autoCreate?: boolean;
  disabled?: boolean;
  onUserPick?: () => void;
}

function Harness({ initial = null, gameType = 2, ...rest }: HarnessProps) {
  form = useForm<Values>({ defaultValues: { hero_draft_config: initial } });
  return (
    <Form {...form}>
      <HeroDraftPresetField
        name="hero_draft_config"
        gameType={gameType}
        {...rest}
      />
    </Form>
  );
}

function renderField(props: HarnessProps = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={client}>
      <Harness {...props} />
    </QueryClientProvider>,
  );
  return {
    ...view,
    rerenderWith: (next: HarnessProps) =>
      view.rerender(
        <QueryClientProvider client={client}>
          <Harness {...next} />
        </QueryClientProvider>,
      ),
  };
}

const trigger = () => screen.getByTestId('hero-draft-preset-select');

function openSelect() {
  fireEvent.pointerDown(trigger(), {
    button: 0,
    ctrlKey: false,
    pointerType: 'mouse',
  });
}

const SELECTION_18 = {
  schema_version: 1,
  preset_key: 'deadlock-18',
  preset_version: '1',
};

beforeEach(() => {
  mockedOptions.mockReset();
});

describe('presetOptionLabel', () => {
  it('formats a single provenance record', () => {
    expect(presetOptionLabel(DL18)).toBe(
      'College Deadlock DCS Season 3, Playoffs — 18 actions',
    );
  });

  it('joins several editions', () => {
    expect(presetOptionLabel(DL16)).toBe(
      'College Deadlock DCS Season 3 · Asia Pacific Pro League Season 1 · Asia Pacific Pro League Season 2 — 16 actions',
    );
  });

  it('never claims official status', () => {
    for (const p of [DL16, DL18, DOTA_PRESET]) {
      expect(presetOptionLabel(p)).not.toMatch(
        /\b(official|endorsed|sanctioned|approved)\b/i,
      );
    }
  });
});

describe('HeroDraftPresetField', () => {
  it('shows a loading state', () => {
    mockedOptions.mockReturnValue(new Promise(() => undefined));
    renderField();
    expect(screen.getByTestId('hero-draft-preset-loading')).toBeInTheDocument();
  });

  it('shows the unavailable state with blocker details', async () => {
    mockedOptions.mockResolvedValue(UNAVAILABLE);
    renderField();
    const notice = await screen.findByTestId('hero-draft-preset-unavailable');
    expect(notice).toHaveTextContent(
      'The Deadlock hero catalog is not verified.',
    );
    expect(screen.queryByTestId('hero-draft-preset-select')).toBeNull();
  });

  it('shows the unavailable state when options fail to load', async () => {
    mockedOptions.mockRejectedValue(new Error('boom'));
    renderField();
    expect(
      await screen.findByTestId('hero-draft-preset-unavailable'),
    ).toHaveTextContent('could not be loaded');
  });

  const CURRENT: ConfigurationStatus = {
    state: 'current',
    resolved_preset_version: '1',
    code: null,
  };

  it('does not flag a valid stored selection while loading', () => {
    mockedOptions.mockReturnValue(new Promise(() => undefined));
    renderField({ initial: SELECTION_18, status: CURRENT });
    expect(screen.getByTestId('hero-draft-preset-loading')).toBeInTheDocument();
    expect(screen.queryByTestId('hero-draft-preset-invalid')).toBeNull();
  });

  it('shows only the unavailable notice for a valid selection when options fail', async () => {
    mockedOptions.mockRejectedValue(new Error('boom'));
    renderField({ initial: SELECTION_18, status: CURRENT });
    await screen.findByTestId('hero-draft-preset-unavailable');
    expect(screen.queryByTestId('hero-draft-preset-invalid')).toBeNull();
  });

  it('flags a schema-invalid stored value while loading', () => {
    mockedOptions.mockReturnValue(new Promise(() => undefined));
    renderField({
      initial: { preset_key: 'withdrawn-x', junk: true },
      status: {
        state: 'invalid',
        resolved_preset_version: null,
        code: 'hero_draft_preset_unknown',
      },
    });
    expect(screen.getByTestId('hero-draft-preset-invalid')).toHaveTextContent(
      'not recognized',
    );
  });

  it('lists Deadlock presets by label', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField();
    await screen.findByTestId('hero-draft-preset-select');
    openSelect();
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([
      presetOptionLabel(DL16),
      presetOptionLabel(DL18),
    ]);
    expect(mockedOptions).toHaveBeenCalledWith(2);
  });

  it('shows the Dota default for a null selection', async () => {
    mockedOptions.mockResolvedValue(DOTA_OPTIONS);
    renderField({ gameType: 1, peoplePerTeam: 5 });
    expect(
      await screen.findByTestId('hero-draft-preset-select'),
    ).toHaveTextContent(`Default — ${presetOptionLabel(DOTA_PRESET)}`);
  });

  it('describes the Dota default as a baseline without tournament wording', async () => {
    mockedOptions.mockResolvedValue(DOTA_OPTIONS);
    renderField({ gameType: 1, peoplePerTeam: 5 });
    const card = await screen.findByTestId('hero-draft-preset-details');
    expect(card).toHaveTextContent('DraftForge Dota baseline.');
    expect(card).toHaveTextContent('Repository baseline b5b843a98');
    expect(card).toHaveTextContent('Compatibility baseline only.');
    expect(card).not.toHaveTextContent('Order used by');
    expect(card).not.toHaveTextContent('Not Valve-official');
    expect(card).not.toHaveTextContent('historical order');
    expect(within(card).queryByRole('link')).toBeNull();
  });

  it('renders the details card and coverage notices', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({ initial: SELECTION_18, peoplePerTeam: 6 });
    const card = await screen.findByTestId('hero-draft-preset-details');
    expect(card).toHaveTextContent(
      'Order used by College Deadlock DCS Season 3',
    );
    expect(card).toHaveTextContent(
      'Not Valve-official; not endorsed by the organizer.',
    );
    expect(card).toHaveTextContent('Side A / Side B');
    expect(card).toHaveTextContent('42 heroes');
    expect(card).toHaveTextContent('build 6899');
    expect(card).toHaveTextContent('historical order on the current hero pool');
    expect(card).toHaveTextContent('Organizer may modify rules at any time.');
    expect(card).toHaveTextContent(
      'Hero pool is the current released pool, not the pool at play time.',
    );
    expect(card).toHaveTextContent('retrieved 2026-12-10');
    expect(card).toHaveTextContent('38899671');
    const link = within(card).getByRole('link', { name: /source/i });
    expect(link).toHaveAttribute(
      'href',
      'https://example.invalid/dcs-playoffs',
    );
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');

    const notices = screen.getByTestId('hero-draft-preset-notices');
    expect(notices).toHaveTextContent('Night Shift publishes no quotable');
    expect(notices).toHaveTextContent('No hero images are shipped');
  });

  it('shows the team-size hint', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({ initial: SELECTION_18, peoplePerTeam: 5 });
    expect(
      await screen.findByText('This preset needs 6 players per team'),
    ).toBeInTheDocument();
  });

  it('omits the team-size hint when sizes match', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({ initial: SELECTION_18, peoplePerTeam: 6 });
    await screen.findByTestId('hero-draft-preset-details');
    expect(screen.queryByText(/This preset needs/)).toBeNull();
  });

  it('shows the required hint for Deadlock with auto-create', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({ autoCreate: true });
    expect(
      await screen.findByTestId('hero-draft-preset-required'),
    ).toBeInTheDocument();
  });

  it('does not show the required hint without auto-create', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({ autoCreate: false });
    await screen.findByTestId('hero-draft-preset-select');
    expect(screen.queryByTestId('hero-draft-preset-required')).toBeNull();
  });

  it('renders the status badge', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({
      initial: SELECTION_18,
      status: { state: 'current', resolved_preset_version: '1', code: null },
    });
    expect(
      await screen.findByTestId('hero-draft-preset-status'),
    ).toHaveTextContent('Current');
  });

  it('renders a server error set on the field', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField();
    await screen.findByTestId('hero-draft-preset-select');
    act(() => {
      form.setError('hero_draft_config', {
        type: 'server',
        message:
          'Choose a Deadlock hero-draft preset before enabling auto-create.',
      });
    });
    expect(
      await screen.findByText(
        'Choose a Deadlock hero-draft preset before enabling auto-create.',
      ),
    ).toBeInTheDocument();
  });

  it('shows an invalid stored value and leaves it untouched', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    const stored = { preset_key: 'withdrawn-x', junk: true };
    renderField({
      initial: stored,
      status: {
        state: 'invalid',
        resolved_preset_version: null,
        code: 'hero_draft_preset_unknown',
      },
    });
    expect(
      await screen.findByTestId('hero-draft-preset-select'),
    ).toHaveTextContent('Invalid stored preset');
    expect(screen.getByTestId('hero-draft-preset-invalid')).toHaveTextContent(
      'not recognized',
    );
    expect(form.getValues('hero_draft_config')).toEqual(stored);
    expect(form.getFieldState('hero_draft_config').isDirty).toBe(false);
  });

  it('keeps a well-formed selection missing from the options untouched', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    const stored = {
      schema_version: 1,
      preset_key: 'withdrawn-x',
      preset_version: '1',
    };
    renderField({
      initial: stored,
      status: {
        state: 'stale',
        resolved_preset_version: null,
        code: 'hero_draft_preset_stale',
      },
    });
    expect(
      await screen.findByTestId('hero-draft-preset-select'),
    ).toHaveTextContent('Unlisted stored preset (withdrawn-x v1)');
    expect(screen.getByTestId('hero-draft-preset-invalid')).toHaveTextContent(
      'withdrawn',
    );
    expect(screen.getByTestId('hero-draft-preset-status')).toHaveTextContent(
      'Preset withdrawn: choose another',
    );
    expect(form.getValues('hero_draft_config')).toEqual(stored);
    expect(form.getFieldState('hero_draft_config').isDirty).toBe(false);
  });

  it('does not change the value when the gameType prop changes', async () => {
    mockedOptions.mockImplementation(async (gameType: number) =>
      gameType === 1 ? DOTA_OPTIONS : DEADLOCK_OPTIONS,
    );
    const view = renderField({ initial: SELECTION_18, gameType: 2 });
    await screen.findByTestId('hero-draft-preset-details');
    view.rerenderWith({ initial: SELECTION_18, gameType: 1 });
    await screen.findByText(/Unlisted stored preset/);
    expect(mockedOptions).toHaveBeenCalledWith(1);
    expect(form.getValues('hero_draft_config')).toEqual(SELECTION_18);
    expect(form.getFieldState('hero_draft_config').isDirty).toBe(false);
  });

  it('calls onUserPick and marks the field dirty on selection', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    const onUserPick = vi.fn();
    renderField({ onUserPick });
    await screen.findByTestId('hero-draft-preset-select');
    openSelect();
    fireEvent.click(
      screen.getByRole('option', { name: presetOptionLabel(DL18) }),
    );
    expect(form.getValues('hero_draft_config')).toEqual(SELECTION_18);
    expect(form.getFieldState('hero_draft_config').isDirty).toBe(true);
    expect(onUserPick).toHaveBeenCalledTimes(1);
  });

  it('labels the explicit default option as a pinned version', async () => {
    mockedOptions.mockResolvedValue(DOTA_OPTIONS);
    renderField({ gameType: 1, peoplePerTeam: 5 });
    await screen.findByTestId('hero-draft-preset-select');
    openSelect();
    expect(
      screen.getByRole('option', {
        name: `${presetOptionLabel(DOTA_PRESET)} (pinned to v1)`,
      }),
    ).toBeInTheDocument();
  });

  it('sets null when the Dota default is picked', async () => {
    mockedOptions.mockResolvedValue(DOTA_OPTIONS);
    const onUserPick = vi.fn();
    renderField({
      gameType: 1,
      initial: {
        schema_version: 1,
        preset_key: 'dota-captains',
        preset_version: '1',
      },
      onUserPick,
    });
    await screen.findByTestId('hero-draft-preset-select');
    openSelect();
    fireEvent.click(screen.getByRole('option', { name: /^Default — / }));
    expect(form.getValues('hero_draft_config')).toBeNull();
    expect(onUserPick).toHaveBeenCalledTimes(1);
  });

  it('disables the select', async () => {
    mockedOptions.mockResolvedValue(DEADLOCK_OPTIONS);
    renderField({ initial: SELECTION_18, disabled: true });
    await screen.findByTestId('hero-draft-preset-select');
    expect(trigger()).toBeDisabled();
  });
});
