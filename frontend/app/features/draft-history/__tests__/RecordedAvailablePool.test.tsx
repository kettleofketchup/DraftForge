// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { RecordedAvailablePool } from '../RecordedAvailablePool';
import type { PinnedContext } from '../selection';
import {
  checkpoint,
  legacyCheckpoint,
  pageCheckpoint,
  pinnedContext,
  recordedPool,
} from './fixtures';

const show = (context: PinnedContext) =>
  render(<RecordedAvailablePool context={context} />, { wrapper: Wrap });

function Wrap({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter>
      <TooltipProvider>{children}</TooltipProvider>
    </MemoryRouter>
  );
}

const leagueless = (players = [{ user_id: 21, draft_mmr: 0 }]) =>
  checkpoint(2, {
    available_pool: {
      ...recordedPool(),
      rating_context: { organization_id: null, league_id: null, game_type: 1 },
      players,
    },
  });

afterEach(cleanup);

describe('RecordedAvailablePool', () => {
  it('lists the recorded players before the pick and marks the picked one', () => {
    show(pinnedContext());
    const section = screen.getByTestId('recorded-pool');
    expect(
      within(section).getByRole('heading', {
        name: 'Available players before pick 2 (recorded)',
      }),
    ).toBeInTheDocument();
    expect(section).toHaveAccessibleName(
      'Available players before pick 2 (recorded)',
    );
    const picked = within(section).getByTestId('recorded-pool-row-21');
    expect(picked).toHaveTextContent('south_member');
    expect(picked).toHaveTextContent('2,500');
    expect(within(picked).getByText('Picked')).toBeInTheDocument();
    const other = within(section).getByTestId('recorded-pool-row-30');
    expect(other).toHaveTextContent('free_agent');
    expect(other).toHaveTextContent('1,800');
    expect(within(other).queryByText('Picked')).toBeNull();
  });

  it('uses the at-checkpoint heading for checkpoints that are not picks', () => {
    show(
      pinnedContext(
        checkpoint(1, {
          kind: 'initialized',
          choice_id: null,
          picker_id: null,
          available_pool: recordedPool('at_checkpoint'),
        }),
      ),
    );
    expect(
      screen.getByRole('heading', {
        name: 'Available players at this checkpoint (recorded)',
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText('Picked')).toBeNull();
  });

  it("names the league organization's MMR as the rating source", () => {
    show(pinnedContext());
    expect(
      screen.getByText(
        "Ratings are the league organization's MMR for this game, as recorded.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/ranking/)).toBeNull();
    expect(screen.queryByText(/no league organization/)).toBeNull();
  });

  it('explains N/A ratings for a draft without a league organization', () => {
    show(pinnedContext(leagueless()));
    expect(
      screen.getByText(
        'This draft has no league organization, so no organization MMR was recorded (N/A).',
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId('recorded-pool-row-21')).toHaveTextContent('N/A');
    expect(screen.queryByText(/ranking/)).toBeNull();
  });

  it('explains N/A ratings for a league that has no organization', () => {
    show(
      pinnedContext(
        checkpoint(2, {
          available_pool: {
            ...recordedPool(),
            rating_context: {
              organization_id: null,
              league_id: 1,
              game_type: 1,
            },
            players: [{ user_id: 21, draft_mmr: 0 }],
          },
        }),
      ),
    );
    expect(
      screen.getByText(
        'This draft has no league organization, so no organization MMR was recorded (N/A).',
      ),
    ).toBeInTheDocument();
  });

  it('shows a skeleton, never an empty table, while only the page summary is loaded', () => {
    const { rerender } = show(pinnedContext(pageCheckpoint(checkpoint(2))));
    expect(screen.getByTestId('recorded-pool-loading')).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.queryByText('No results.')).toBeNull();

    rerender(<RecordedAvailablePool context={pinnedContext()} />);
    expect(screen.queryByTestId('recorded-pool-loading')).toBeNull();
    expect(screen.getByTestId('recorded-pool-row-21')).toBeInTheDocument();
    expect(screen.getByTestId('recorded-pool-row-30')).toBeInTheDocument();
  });

  it('says the pool was not recorded for a legacy checkpoint, with no action', () => {
    show(pinnedContext(legacyCheckpoint(2)));
    expect(screen.getByTestId('recorded-pool-not-recorded')).toHaveTextContent(
      'Available players were not recorded for this checkpoint.',
    );
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('shows every player of a 30-player pool on one page with no pager', () => {
    const players = Array.from({ length: 30 }, (_, i) => ({
      user_id: 1000 + i,
      draft_mmr: 5000 - i * 100,
    }));
    show(
      pinnedContext(
        checkpoint(2, {
          choice_id: 1000,
          available_pool: recordedPool('before_pick', players),
        }),
      ),
    );
    const section = screen.getByTestId('recorded-pool');
    // The lowest-rated player sorts last: it would be on a second page if the table paged.
    expect(
      within(section).getByTestId('recorded-pool-row-1029'),
    ).toHaveTextContent('2,100');
    for (const { user_id } of players)
      expect(
        within(section).getByTestId(`recorded-pool-row-${user_id}`),
      ).toBeInTheDocument();
    expect(within(section).queryAllByTestId('data-table-prev')).toHaveLength(0);
    expect(within(section).queryAllByTestId('data-table-next')).toHaveLength(0);
  });

  it('names a deleted player by pk', () => {
    show(
      pinnedContext(
        checkpoint(2, {
          available_pool: recordedPool('before_pick', [
            { user_id: 21, draft_mmr: 2500 },
            { user_id: 9500, draft_mmr: 3100 },
          ]),
        }),
      ),
    );
    expect(screen.getByTestId('recorded-pool-row-9500')).toHaveTextContent(
      'Player #9500',
    );
  });
});
