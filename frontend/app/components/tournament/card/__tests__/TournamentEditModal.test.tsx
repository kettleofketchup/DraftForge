// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { I18nextProvider } from 'react-i18next';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { updateTournament } from '~/components/api/api';
import { TooltipProvider } from '~/components/ui/tooltip';
import { createI18nInstance } from '~/i18n/config';
import type { TournamentType } from '../../types';
import { TournamentEditModal } from '../TournamentEditModal';

vi.mock('~/components/api/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('~/components/api/api')>();
  return {
    ...actual,
    updateTournament: vi.fn(),
    getLeagues: vi.fn().mockResolvedValue([]),
  };
});
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

function Wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <I18nextProvider i18n={createI18nInstance('en')}>
      <QueryClientProvider client={qc}>
        <TooltipProvider>{children}</TooltipProvider>
      </QueryClientProvider>
    </I18nextProvider>
  );
}

function renderModal(tournament_type: string) {
  const tournament = {
    pk: 5,
    name: 'Cup',
    date_played: '2026-12-01T19:00:00',
    timezone: 'America/New_York',
    state: 'future',
    tournament_type,
    league: null,
  } as unknown as TournamentType;
  return render(
    <TournamentEditModal
      open
      onOpenChange={() => {}}
      tournament={tournament}
    />,
    { wrapper: Wrapper },
  );
}

describe('TournamentEditModal tournament type', () => {
  afterEach(() => {
    vi.mocked(updateTournament).mockReset();
  });

  it('hides the type field for an inhouse and sends the type back', async () => {
    vi.mocked(updateTournament).mockResolvedValue({} as never);
    renderModal('inhouse');
    expect(screen.queryByTestId('tournament-type-select')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(updateTournament).toHaveBeenCalled());
    expect(vi.mocked(updateTournament).mock.calls[0][1]).toMatchObject({
      tournament_type: 'inhouse',
    });
  });

  it('shows the type field for a swiss tournament', () => {
    renderModal('swiss');
    expect(screen.getByTestId('tournament-type-select')).toHaveTextContent(
      'Swiss Bracket',
    );
  });
});
