// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventRepeaterType } from '~/components/api/api';
import {
  openTab,
  orgDefaults,
  repeater,
  submit,
  Wrapper,
} from './eventModalFixtures';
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
  updateRepeater: vi.fn(),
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
  useUpdateEventRepeaterMutation: () => ({
    mutateAsync: api.updateRepeater,
    isPending: false,
  }),
}));
vi.mock('~/hooks/useLobbyPassword', () => ({
  useRepeaterLobbyPassword: () => ({ data: undefined }),
}));
vi.mock('../form/sections/EventLobbyFields', () => ({
  EventLobbyFields: () => null,
}));
vi.mock('../form/fields/TimezoneField', () => ({ TimezoneField: () => null }));
vi.mock('../ScopedDiscordConfigSection', () => ({
  ScopedDiscordConfigSection: () => null,
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { EditRepeaterModal } from '../EditRepeaterModal';

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getOrgEventDefaults.mockResolvedValue(orgDefaults);
  api.getHeroDraftOptions.mockImplementation(optionsFor);
  api.updateRepeater.mockResolvedValue({});
});

const deadlockSeries: EventRepeaterType = {
  ...repeater,
  game_type: 2,
  people_per_team: 6,
  hero_draft_config: selection('deadlock-16'),
};

async function renderModal(r: EventRepeaterType) {
  render(<EditRepeaterModal repeater={r} open onOpenChange={() => {}} />, {
    wrapper: Wrapper,
  });
  openTab(/tournament/i);
  await screen.findByTestId('hero-draft-preset-select');
}

async function sentPayload() {
  submit();
  await waitFor(() => expect(api.updateRepeater).toHaveBeenCalled());
  return api.updateRepeater.mock.calls[0][0] as Record<string, unknown>;
}

describe('EditRepeaterModal hero-draft preset', () => {
  it('omits the stored preset when only the name changes', async () => {
    await renderModal(deadlockSeries);
    openTab(/event/i);
    fireEvent.change(screen.getByTestId('edit-series-name-input'), {
      target: { value: 'Renamed' },
    });
    const payload = await sentPayload();
    expect(payload.name).toBe('Renamed');
    expect(payload).not.toHaveProperty('hero_draft_config');
  });

  it('sends a user pick', async () => {
    await renderModal(deadlockSeries);
    await pickPreset(/College Deadlock Playoffs/);
    expect((await sentPayload()).hero_draft_config).toEqual(
      selection('deadlock-18'),
    );
  });

  it('resets a Dota preset to null when the user switches to Deadlock', async () => {
    await renderModal({
      ...repeater,
      hero_draft_config: selection('dota-captains'),
    });
    await pickGame('edit-series-game-select', 2);
    const payload = await sentPayload();
    expect(payload.game_type).toBe(2);
    expect(payload.hero_draft_config).toBeNull();
  });

  it('shows the server error on the field', async () => {
    api.updateRepeater.mockRejectedValue({
      response: {
        status: 400,
        data: { hero_draft_config: [DEADLOCK_REQUIRED_DETAIL] },
      },
    });
    await renderModal(deadlockSeries);
    await pickPreset(/College Deadlock Playoffs/);
    submit();
    expect(await screen.findByText(DEADLOCK_REQUIRED_DETAIL)).toBeVisible();
  });
});
