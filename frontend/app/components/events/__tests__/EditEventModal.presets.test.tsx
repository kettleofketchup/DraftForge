// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventType } from '../schemas';
import {
  event,
  openTab,
  orgDefaults,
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
  updateEvent: vi.fn(),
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
  useUpdateEventMutation: () => ({
    mutateAsync: api.updateEvent,
    isPending: false,
  }),
}));
vi.mock('~/hooks/useLobbyPassword', () => ({
  useEventLobbyPassword: () => ({ data: undefined }),
  useRegenerateEventLobbyPassword: () => ({
    mutateAsync: vi.fn(),
    isPending: false,
  }),
}));
vi.mock('~/components/league/LeagueCombobox', () => ({
  LeagueCombobox: () => null,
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

import { EditEventModal } from '../EditEventModal';

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getOrgEventDefaults.mockResolvedValue(orgDefaults);
  api.getHeroDraftOptions.mockImplementation(optionsFor);
  api.updateEvent.mockResolvedValue({});
});

const deadlockEvent: EventType = {
  ...event,
  game_type: 2,
  people_per_team: 6,
  hero_draft_config: selection('deadlock-16'),
  hero_draft_config_status: {
    state: 'current',
    code: null,
    resolved_preset_version: '1',
  },
};

async function renderModal(e: EventType) {
  render(<EditEventModal event={e} open onOpenChange={() => {}} />, {
    wrapper: Wrapper,
  });
  openTab(/tournament/i);
  await screen.findByTestId('hero-draft-preset-select');
}

function rename() {
  openTab(/event/i);
  fireEvent.change(screen.getByTestId('edit-event-name-input'), {
    target: { value: 'Renamed' },
  });
}

async function sentPayload() {
  submit();
  await waitFor(() => expect(api.updateEvent).toHaveBeenCalled());
  return api.updateEvent.mock.calls[0][0] as Record<string, unknown>;
}

describe('EditEventModal hero-draft preset', () => {
  it('opening EditEventModal for a Deadlock event keeps the stored preset and omits it from the payload', async () => {
    await renderModal(deadlockEvent);
    expect(screen.getByTestId('hero-draft-preset-select')).toHaveTextContent(
      'College Deadlock Groups',
    );
    expect(screen.getByTestId('hero-draft-preset-status')).toHaveTextContent(
      'Current',
    );
    rename();
    const payload = await sentPayload();
    expect(payload.name).toBe('Renamed');
    expect(payload).not.toHaveProperty('hero_draft_config');
  });

  it('keeps an invalid stored selection untouched on save', async () => {
    await renderModal({
      ...deadlockEvent,
      hero_draft_config: { preset_key: 'withdrawn-x', preset_version: 1 },
      hero_draft_config_status: {
        state: 'invalid',
        code: 'hero_draft_preset_unknown',
        resolved_preset_version: null,
      },
    });
    expect(
      await screen.findByTestId('hero-draft-preset-invalid'),
    ).toHaveTextContent('not recognized');
    rename();
    expect(await sentPayload()).not.toHaveProperty('hero_draft_config');
  });

  it('sends a user pick', async () => {
    await renderModal(deadlockEvent);
    await pickPreset(/College Deadlock Playoffs/);
    expect((await sentPayload()).hero_draft_config).toEqual(
      selection('deadlock-18'),
    );
  });

  it('edit: switching Dota to Deadlock sends null', async () => {
    await renderModal({
      ...event,
      hero_draft_config: selection('dota-captains'),
    });
    await pickGame('edit-event-game-select', 2);
    const payload = await sentPayload();
    expect(payload.game_type).toBe(2);
    expect(payload.people_per_team).toBe(6);
    expect(payload.hero_draft_config).toBeNull();
    expect(api.getOrgEventDefaults).not.toHaveBeenCalled();
  });

  it('shows the server error on the field', async () => {
    api.updateEvent.mockRejectedValue({
      response: {
        status: 400,
        data: { hero_draft_config: [DEADLOCK_REQUIRED_DETAIL] },
      },
    });
    await renderModal(deadlockEvent);
    rename();
    submit();
    openTab(/tournament/i);
    expect(await screen.findByText(DEADLOCK_REQUIRED_DETAIL)).toBeVisible();
  });
});
