// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { orgDefaults, Wrapper } from './eventModalFixtures';
import {
  DEADLOCK_REQUIRED_DETAIL,
  optionsFor,
  pickGame,
  pickPreset,
  selection,
} from './heroDraftPresetFixtures';

const api = vi.hoisted(() => ({
  getOrgEventDefaults: vi.fn(),
  getHeroDraftOptions: vi.fn(),
  updateDefaults: vi.fn(),
}));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getOrgEventDefaults: api.getOrgEventDefaults,
  getDiscordChannels: vi.fn().mockResolvedValue([]),
  getDiscordRoles: vi.fn().mockResolvedValue([]),
  getLeagues: vi.fn().mockResolvedValue([]),
}));
vi.mock('~/components/herodraft/api', () => ({
  getHeroDraftOptions: api.getHeroDraftOptions,
}));
vi.mock('~/hooks/useEvent', () => ({
  useUpdateOrgDefaultsMutation: () => ({
    mutateAsync: api.updateDefaults,
    isPending: false,
  }),
}));
vi.mock('../ScopedDiscordConfigSection', () => ({
  ScopedDiscordConfigSection: () => null,
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { OrgEventDefaultsHarness } from './orgEventDefaultsHarness';

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getOrgEventDefaults.mockResolvedValue({
    ...orgDefaults,
    game_type: 2,
    people_per_team: 6,
    hero_draft_config: selection('deadlock-16'),
  });
  api.getHeroDraftOptions.mockImplementation(optionsFor);
  api.updateDefaults.mockResolvedValue({});
});

async function renderDefaults() {
  render(<OrgEventDefaultsHarness organizationId={1} />, { wrapper: Wrapper });
  fireEvent.mouseDown(
    await screen.findByTestId('org-defaults-tab-defaults-tournament'),
    { button: 0, ctrlKey: false },
  );
  await screen.findByTestId('hero-draft-preset-select');
}

function save() {
  fireEvent.click(screen.getByTestId('form-dialog-submit'));
}

async function savedData() {
  save();
  await waitFor(() => expect(api.updateDefaults).toHaveBeenCalled());
  return api.updateDefaults.mock.calls[0][0].data as Record<string, unknown>;
}

describe('org event defaults hero-draft preset', () => {
  it('omits the stored default when the preset is unchanged', async () => {
    await renderDefaults();
    fireEvent.change(screen.getByTestId('org-defaults-tournament-name-input'), {
      target: { value: 'Renamed Cup' },
    });
    const data = await savedData();
    expect(data.tournament_name).toBe('Renamed Cup');
    expect(data).not.toHaveProperty('hero_draft_config');
  });

  it('sends a user pick', async () => {
    await renderDefaults();
    await pickPreset(/College Deadlock Playoffs/);
    expect((await savedData()).hero_draft_config).toEqual(
      selection('deadlock-18'),
    );
  });

  it('clears the preset when the user switches game', async () => {
    await renderDefaults();
    await pickGame('org-defaults-game-select', 1);
    const data = await savedData();
    expect(data.game_type).toBe(1);
    expect(data.hero_draft_config).toBeNull();
  });

  it('shows the server error on the field', async () => {
    api.updateDefaults.mockRejectedValue({
      response: {
        status: 400,
        data: { hero_draft_config: [DEADLOCK_REQUIRED_DETAIL] },
      },
    });
    await renderDefaults();
    await pickPreset(/College Deadlock Playoffs/);
    save();
    expect(await screen.findByText(DEADLOCK_REQUIRED_DETAIL)).toBeVisible();
  });
});
