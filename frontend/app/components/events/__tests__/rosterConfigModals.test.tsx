// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RosterTemplate } from '../rosters.generated';
import {
  event,
  openTab,
  orgDefaults,
  repeater,
  submit,
  Wrapper,
} from './eventModalFixtures';

const api = vi.hoisted(() => ({
  createSeriesOneOffEvent: vi.fn(),
  getOrgEventDefaults: vi.fn(),
  mutateAsync: vi.fn(),
}));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  createSeriesOneOffEvent: api.createSeriesOneOffEvent,
  getOrgEventDefaults: api.getOrgEventDefaults,
  fetchCurrentUser: vi.fn().mockResolvedValue({}),
  getDiscordChannels: vi.fn().mockResolvedValue([]),
  getDiscordRoles: vi.fn().mockResolvedValue([]),
  getLeagues: vi.fn().mockResolvedValue([]),
}));

vi.mock('~/hooks/useEvent', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/hooks/useEvent')>()),
  useUpdateEventMutation: () => ({
    mutateAsync: api.mutateAsync,
    isPending: false,
  }),
  useUpdateEventRepeaterMutation: () => ({
    mutateAsync: api.mutateAsync,
    isPending: false,
  }),
  useUpdateOrgDefaultsMutation: () => ({
    mutateAsync: api.mutateAsync,
    isPending: false,
  }),
}));

vi.mock('~/hooks/useLobbyPassword', () => ({
  useEventLobbyPassword: () => ({ data: undefined }),
  useRepeaterLobbyPassword: () => ({ data: undefined }),
  useRegenerateEventLobbyPassword: () => ({
    mutateAsync: vi.fn(),
    isPending: false,
  }),
}));

vi.mock('~/hooks/useGateMetrics', () => ({
  useGateMetrics: () => ({
    data: [
      {
        key: 'dota_mmr_reported',
        label: 'Reported Dota MMR',
        default_unit: 'mmr',
      },
    ],
  }),
}));

vi.mock('~/components/league/LeagueCombobox', () => ({
  LeagueCombobox: () => null,
}));
vi.mock('../form/sections/EventTournamentFields', () => ({
  EventTournamentFields: () => null,
}));
vi.mock('../form/sections/EventLobbyFields', () => ({
  EventLobbyFields: () => null,
}));
vi.mock('../form/fields/TimezoneField', () => ({ TimezoneField: () => null }));
vi.mock('../DiscordRolePicker', () => ({ DiscordRolePicker: () => null }));

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { CreateSeriesEventModal } from '../CreateSeriesEventModal';
import { EditEventModal } from '../EditEventModal';
import { EditRepeaterModal } from '../EditRepeaterModal';
import { OrgEventDefaultsHarness } from './orgEventDefaultsHarness';

const TEMPLATE: RosterTemplate = {
  rosters: [
    {
      key: 'high',
      name: 'High',
      capacity: 10,
      gates: [
        {
          metric: 'dota_mmr_reported',
          unit: 'mmr',
          min: 4000,
          max: null,
          band_size: 500,
          band_count: 2,
          on_missing: 'out_of_range',
        },
      ],
      special_seats: [
        {
          kind: 'captain',
          count: 2,
          label: 'Captains',
          role_id: null,
          fill_mode: 'staff_grant',
          maybe_allowed: false,
        },
      ],
    },
    { key: 'low', name: 'Low', capacity: 6, gates: [], special_seats: [] },
  ],
};
const ROSTER_SETTINGS = {
  roster_template: TEMPLATE,
  maybe_placement: 'fill_list',
  multi_roster_fit: 'first_roster',
  pre_cull_promotion: 'main_tier0_only',
  allow_single_game_signups: true,
} as const;
const SENT = { ...ROSTER_SETTINGS, max_players: 16 };

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.mutateAsync.mockResolvedValue({});
  api.createSeriesOneOffEvent.mockResolvedValue({ id: 5 });
  api.getOrgEventDefaults.mockResolvedValue(orgDefaults);
});

async function expectRostersShown() {
  openTab(/rosters/i);
  expect(await screen.findByTestId('roster-0-name')).toHaveValue('High');
  expect(screen.getByTestId('roster-1-name')).toHaveValue('Low');
  expect(screen.getByTestId('roster-0-gate-0-min')).toHaveValue(4000);
  expect(screen.getByTestId('roster-0-seat-total')).toHaveTextContent(
    'Special seats: 2 of 10',
  );
}

describe('roster settings round-trip', () => {
  it('EditEventModal loads the template and sends it back', async () => {
    render(
      <EditEventModal
        event={{ ...event, ...ROSTER_SETTINGS, max_players: 3 }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    await expectRostersShown();
    expect(screen.getByTestId('roster-max-players-input')).toHaveValue('16');
    expect(screen.getByTestId('roster-sync-warning')).toBeInTheDocument();
    submit();
    await waitFor(() => expect(api.mutateAsync).toHaveBeenCalled());
    expect(api.mutateAsync.mock.calls[0][0]).toMatchObject(SENT);
  });

  it('EditEventModal with a single roster sends a null template', async () => {
    render(
      <EditEventModal
        event={{ ...event, max_players: 12 }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    openTab(/rosters/i);
    expect(await screen.findByTestId('roster-max-players-input')).toHaveValue(
      12,
    );
    submit();
    await waitFor(() => expect(api.mutateAsync).toHaveBeenCalled());
    expect(api.mutateAsync.mock.calls[0][0]).toMatchObject({
      roster_template: null,
      max_players: 12,
    });
  });

  it('EditRepeaterModal loads the template and sends it back', async () => {
    render(
      <EditRepeaterModal
        repeater={{ ...repeater, ...ROSTER_SETTINGS }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    await expectRostersShown();
    submit();
    await waitFor(() => expect(api.mutateAsync).toHaveBeenCalled());
    expect(api.mutateAsync.mock.calls[0][0]).toMatchObject(SENT);
  });

  it('a one-off series event starts from the series template', async () => {
    render(
      <CreateSeriesEventModal
        repeater={{ ...repeater, ...ROSTER_SETTINGS }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    await expectRostersShown();
  });

  it('org defaults load the template and send it back', async () => {
    api.getOrgEventDefaults.mockResolvedValue({
      ...orgDefaults,
      ...ROSTER_SETTINGS,
    });
    render(<OrgEventDefaultsHarness organizationId={1} />, {
      wrapper: Wrapper,
    });
    await waitFor(() => expect(api.getOrgEventDefaults).toHaveBeenCalled());
    await expectRostersShown();
    expect(screen.getByTestId('org-defaults-max-players-input')).toHaveValue(
      '16',
    );
    submit();
    await waitFor(() => expect(api.mutateAsync).toHaveBeenCalled());
    expect(api.mutateAsync.mock.calls[0][0]).toMatchObject({
      id: orgDefaults.id,
      data: SENT,
    });
  });
});

describe('roster template server errors', () => {
  it('shows each backend error at its input', async () => {
    api.mutateAsync.mockRejectedValue({
      response: {
        status: 400,
        data: {
          roster_template: [
            'rosters.1: Special seats (8) exceed capacity (6).',
            'rosters.0.gates.0.band_size: Input should be greater than 0',
          ],
        },
      },
    });
    render(
      <EditEventModal
        event={{ ...event, ...ROSTER_SETTINGS }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    openTab(/rosters/i);
    await screen.findByTestId('roster-0-name');
    submit();
    expect(
      await screen.findByText('Special seats (8) exceed capacity (6).'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Input should be greater than 0'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('edit-event-tab-rosters')).toHaveAttribute(
      'data-invalid',
    );
  });
});
