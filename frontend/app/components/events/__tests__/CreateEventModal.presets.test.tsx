// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';
import { openTab, orgDefaults, submit, Wrapper } from './eventModalFixtures';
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
  createEvent: vi.fn(),
  createRepeater: vi.fn(),
}));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getOrgEventDefaults: api.getOrgEventDefaults,
  fetchCurrentUser: vi.fn().mockResolvedValue({}),
  fetchOrganization: vi.fn().mockResolvedValue({ pk: 1, staff_ids: [] }),
  getDiscordChannels: vi.fn().mockResolvedValue([]),
  getDiscordRoles: vi.fn().mockResolvedValue([]),
  getLeagues: vi.fn().mockResolvedValue([]),
}));
vi.mock('~/components/herodraft/api', () => ({
  getHeroDraftOptions: api.getHeroDraftOptions,
}));
vi.mock('~/hooks/useEvent', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/hooks/useEvent')>()),
  useCreateEventMutation: () => ({
    mutateAsync: api.createEvent,
    isPending: false,
  }),
  useCreateEventRepeaterMutation: () => ({
    mutateAsync: api.createRepeater,
    isPending: false,
  }),
}));
vi.mock('~/components/league/LeagueCombobox', () => ({
  LeagueCombobox: () => null,
}));
// Stands in for a user who picked a timezone when the org defaults did not load.
vi.mock('../form/fields/TimezoneField', async () => {
  const { useFormContext } = await import('react-hook-form');
  const { useEffect } = await import('react');
  return {
    TimezoneField: () => {
      const { getValues, setValue } = useFormContext();
      useEffect(() => {
        if (!getValues('timezone')) setValue('timezone', 'UTC');
      }, [getValues, setValue]);
      return null;
    },
  };
});
vi.mock('../DiscordChannelPicker', () => ({
  DiscordChannelPicker: () => null,
}));
vi.mock('../DiscordRolePicker', () => ({ DiscordRolePicker: () => null }));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { CreateEventModal } from '../CreateEventModal';

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-11-25T12:00:00Z'));
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getOrgEventDefaults.mockResolvedValue(orgDefaults);
  api.getHeroDraftOptions.mockImplementation(optionsFor);
  api.createEvent.mockResolvedValue({ id: 99 });
  api.createRepeater.mockResolvedValue({ id: 98 });
});

afterEach(() => {
  vi.useRealTimers();
});

async function renderReady() {
  render(<CreateEventModal open onOpenChange={() => {}} organizationId={1} />, {
    wrapper: Wrapper,
  });
  fireEvent.change(await screen.findByTestId('event-name-input'), {
    target: { value: 'Night 5' },
  });
  fireEvent.change(screen.getByTestId('event-scheduled-input'), {
    target: { value: '2026-12-04T18:00' },
  });
  openTab(/tournament/i);
  fireEvent.change(screen.getByTestId('event-tournament-name-input'), {
    target: { value: 'Cup' },
  });
  await screen.findByTestId('hero-draft-preset-select');
}

async function postedPayload() {
  submit();
  await waitFor(() => expect(api.createEvent).toHaveBeenCalled());
  return api.createEvent.mock.calls[0][0].payload as Record<string, unknown>;
}

describe('CreateEventModal hero-draft preset', () => {
  it('create: omits hero_draft_config when untouched after defaults failed', async () => {
    api.getOrgEventDefaults.mockRejectedValue(new Error('500'));
    await renderReady();
    expect(await postedPayload()).not.toHaveProperty('hero_draft_config');
  });

  it('create: switching to Deadlock after defaults failed omits hero_draft_config', async () => {
    api.getOrgEventDefaults.mockRejectedValue(new Error('500'));
    await renderReady();
    await pickGame('event-game-select', 2);
    const payload = await postedPayload();
    expect(payload.game_type).toBe(2);
    expect(payload.people_per_team).toBe(6);
    expect(payload).not.toHaveProperty('hero_draft_config');
  });

  it('create: omits hero_draft_config when defaults loaded and the user did not pick', async () => {
    api.getOrgEventDefaults.mockResolvedValue({
      ...orgDefaults,
      hero_draft_config: selection('dota-captains'),
    });
    await renderReady();
    expect(await postedPayload()).not.toHaveProperty('hero_draft_config');
  });

  it('create: includes hero_draft_config when the user picked', async () => {
    await renderReady();
    await pickGame('event-game-select', 2);
    await pickPreset(/College Deadlock Playoffs/);
    expect((await postedPayload()).hero_draft_config).toEqual(
      selection('deadlock-18'),
    );
  });

  it('create: a game switch to the org default game sends that default', async () => {
    api.getOrgEventDefaults.mockResolvedValue({
      ...orgDefaults,
      game_type: 2,
      people_per_team: 6,
      hero_draft_config: selection('deadlock-16'),
    });
    await renderReady();
    await pickGame('event-game-select', 1);
    await pickGame('event-game-select', 2);
    expect((await postedPayload()).hero_draft_config).toEqual(
      selection('deadlock-16'),
    );
  });

  it('shows the server error on the field', async () => {
    api.createEvent.mockRejectedValue({
      response: {
        status: 400,
        data: { hero_draft_config: [DEADLOCK_REQUIRED_DETAIL] },
      },
    });
    await renderReady();
    submit();
    expect(await screen.findByText(DEADLOCK_REQUIRED_DETAIL)).toBeVisible();
  });
});
