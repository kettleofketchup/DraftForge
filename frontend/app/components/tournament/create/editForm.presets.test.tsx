// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { I18nextProvider } from 'react-i18next';
import { MemoryRouter } from 'react-router';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { createTournament, updateTournament } from '~/components/api/api';
import {
  DEADLOCK_REQUIRED_DETAIL,
  optionsFor,
  pickPreset,
  selection,
} from '~/components/events/__tests__/heroDraftPresetFixtures';
import { getHeroDraftOptions } from '~/components/herodraft/api';
import { TooltipProvider } from '~/components/ui/tooltip';
import { createI18nInstance } from '~/i18n/config';
import type { TournamentClassType } from '../types';
import { TournamentEditForm } from './editForm';

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  updateTournament: vi.fn(),
  createTournament: vi.fn(),
  getLeagues: vi.fn().mockResolvedValue([]),
}));
vi.mock('~/components/herodraft/api', () => ({
  getHeroDraftOptions: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('~/store/userStore', async () => {
  const { create } = await import('zustand');
  return {
    useUserStore: create(() => ({
      currentUser: { pk: 1, is_staff: true, is_superuser: false },
      getTournaments: () => Promise.resolve(),
    })),
  };
});

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

beforeEach(() => {
  vi.mocked(updateTournament)
    .mockReset()
    .mockResolvedValue({} as never);
  vi.mocked(createTournament)
    .mockReset()
    .mockResolvedValue({} as never);
  vi.mocked(getHeroDraftOptions).mockReset().mockImplementation(optionsFor);
});

function Wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <I18nextProvider i18n={createI18nInstance('en')}>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter>{children}</MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </I18nextProvider>
  );
}

const deadlockTournament = {
  pk: 5,
  name: 'Cup',
  date_played: '2026-12-01T19:00:00',
  timezone: 'America/New_York',
  state: 'future',
  tournament_type: 'double_elimination',
  league: null,
  source_event: { id: 3, name: 'Night', event_repeater: null },
  auto_create_hero_drafts: true,
  game_type: 2,
  game_mode: 'normal',
  draft_options: {
    timer_enabled: true,
    grace_time_ms: 30000,
    reserve_time_ms: 30000,
    timeout_action: 'skip_turn',
    hero_draft_config: selection('deadlock-16'),
    hero_draft_config_status: {
      state: 'current',
      code: null,
      resolved_preset_version: '1',
    },
  },
} as unknown as TournamentClassType;

async function renderForm(tourn: TournamentClassType) {
  render(
    <TournamentEditForm
      open
      onOpenChange={() => {}}
      title="Tournament"
      tourn={tourn}
      canEdit
    />,
    { wrapper: Wrapper },
  );
  fireEvent.mouseDown(screen.getByTestId('tournament-form-tab-config'), {
    button: 0,
    ctrlKey: false,
  });
  await screen.findByTestId('hero-draft-preset-select');
}

const submit = () => fireEvent.submit(screen.getByTestId('tournament-form'));

async function sentDraftOptions() {
  submit();
  await waitFor(() => expect(updateTournament).toHaveBeenCalled());
  const payload = vi.mocked(updateTournament).mock.calls[0][1];
  return payload.draft_options as Record<string, unknown>;
}

describe('TournamentEditForm hero-draft preset', () => {
  it('omits an unchanged stored preset from draft_options', async () => {
    await renderForm(deadlockTournament);
    expect(screen.getByTestId('hero-draft-preset-select')).toHaveTextContent(
      'College Deadlock Groups',
    );
    expect(await sentDraftOptions()).not.toHaveProperty('hero_draft_config');
  });

  it('sends a user pick in draft_options', async () => {
    await renderForm(deadlockTournament);
    await pickPreset(/College Deadlock Playoffs/);
    expect((await sentDraftOptions()).hero_draft_config).toEqual(
      selection('deadlock-18'),
    );
  });

  it('maps nested draft_options.hero_draft_config errors onto the field', async () => {
    vi.mocked(updateTournament).mockRejectedValue({
      response: {
        status: 400,
        data: {
          draft_options: { hero_draft_config: [DEADLOCK_REQUIRED_DETAIL] },
        },
      },
    });
    await renderForm(deadlockTournament);
    submit();
    expect(await screen.findByText(DEADLOCK_REQUIRED_DETAIL)).toBeVisible();
    expect(
      screen
        .getByTestId('tournament-form-tab-config')
        .getAttribute('data-state'),
    ).toBe('active');
  });

  it('tournament create renders the Dota picker', async () => {
    await renderForm({} as TournamentClassType);
    await waitFor(() =>
      expect(screen.getByTestId('hero-draft-preset-select')).toHaveTextContent(
        /Default/,
      ),
    );
    expect(getHeroDraftOptions).toHaveBeenCalledWith(1);
  });
});
