// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import { RecordedPickLog } from '../RecordedPickLog';
import type { PinnedContext } from '../selection';
import {
  RUN_ID,
  checkpoint,
  cpId,
  pinnedContext,
  roundFacts,
} from './fixtures';

const TOURNAMENT = 5;
const DRAFT = 9;
const LIVE_ROUND = { pk: 104, pick_number: 4 };

function Wrap({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter>
      <TooltipProvider>{children}</TooltipProvider>
    </MemoryRouter>
  );
}

const show = (context: PinnedContext) =>
  render(<RecordedPickLog context={context} />, { wrapper: Wrap });

const pickedRounds = () =>
  roundFacts.map((r) => ({ ...r, choice_id: r.choice_id ?? 30 }));

beforeEach(() => {
  useTournamentStore.setState({ draftHistory: null, autoAdvance: true });
  useUserStore.setState({
    tournament: { pk: TOURNAMENT } as never,
    draft: { pk: DRAFT } as never,
    curDraftRound: LIVE_ROUND as never,
  });
});

afterEach(cleanup);

describe('RecordedPickLog', () => {
  it('lists the picks so far under a labelled heading', () => {
    show(pinnedContext());
    const section = screen.getByTestId('recorded-pick-log');
    expect(section).toHaveAccessibleName('Picks so far');
    const first = within(section).getByTestId('recorded-pick-log-row-1');
    expect(first).toHaveTextContent('Team North');
    expect(first).toHaveTextContent('north_captain');
    expect(first).toHaveTextContent('Player #13');
    const second = within(section).getByTestId('recorded-pick-log-row-2');
    expect(second).toHaveTextContent('Team South');
    expect(second).toHaveTextContent('south_captain');
    expect(second).toHaveTextContent('south_member');
    expect(within(section).queryByTestId('recorded-pick-log-row-3')).toBeNull();
  });

  it('marks the pinned pick as the current row', () => {
    show(pinnedContext());
    expect(screen.getByTestId('recorded-pick-log-row-2')).toHaveAttribute(
      'aria-current',
      'true',
    );
    expect(screen.getByTestId('recorded-pick-log-row-1')).not.toHaveAttribute(
      'aria-current',
    );
  });

  it('names the tie column and announces a won tie roll', () => {
    const rounds = roundFacts.map((r) =>
      r.round_id === 101 ? { ...r, was_tie: true } : { ...r },
    );
    show(pinnedContext(checkpoint(2, { rounds })));
    expect(
      screen.getByRole('columnheader', { name: 'Tie' }),
    ).toBeInTheDocument();
    const cell = screen.getByRole('cell', { name: 'Won tie roll' });
    const row = within(screen.getByTestId('recorded-pick-log-row-1'));
    expect(row.getByRole('cell', { name: 'Won tie roll' })).toBe(cell);
    expect(cell).toHaveClass('hidden', 'md:table-cell');
    expect(cell.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(cell.querySelector('[title="Won tie roll"]')).not.toBeNull();
    // Below md the tie column hides and the picked cell carries the mark.
    const marked = row.getAllByRole('cell', { name: /won tie roll/i });
    expect(marked).toHaveLength(2);
    const picked = marked.find((c) => c !== cell);
    expect(
      picked?.querySelector('.md\\:hidden [title="Won tie roll"]'),
    ).not.toBeNull();
    expect(
      within(screen.getByTestId('recorded-pick-log-row-2')).queryAllByTitle(
        'Won tie roll',
      ),
    ).toHaveLength(0);
  });

  it('keeps names on a pre-capture pick and says it has no snapshot', () => {
    const rounds = roundFacts.map((r) =>
      r.round_id === 101 ? { ...r, committed_checkpoint_id: null } : { ...r },
    );
    show(pinnedContext(checkpoint(2, { rounds })));
    const row = screen.getByTestId('recorded-pick-log-row-1');
    expect(row).toHaveTextContent('Player #13');
    expect(row).toHaveTextContent('Team North');
    expect(within(row).getByText('No snapshot')).toBeInTheDocument();
    expect(within(row).queryByRole('button', { name: /view/i })).toBeNull();
  });

  it('pins the row checkpoint on View without moving curDraftRound', () => {
    show(pinnedContext());
    const row = screen.getByTestId('recorded-pick-log-row-1');
    fireEvent.click(within(row).getByRole('button', { name: /view/i }));
    expect(useTournamentStore.getState().draftHistory).toEqual({
      tournamentId: TOURNAMENT,
      draftId: DRAFT,
      runId: RUN_ID,
      pickNumber: 1,
      selection: { mode: 'pinned', checkpointId: cpId(1) },
    });
    expect(useTournamentStore.getState().autoAdvance).toBe(false);
    expect(useUserStore.getState().curDraftRound).toBe(LIVE_ROUND);
  });

  it('shows all 30 picks on one page with no pager', () => {
    const rounds = Array.from({ length: 30 }, (_, i) => ({
      ...pickedRounds()[i % 4],
      round_id: 500 + i,
      pick_number: i + 1,
      choice_id: 1000 + i,
      committed_checkpoint_id: cpId(100 + i),
    }));
    show(
      pinnedContext(checkpoint(31, { rounds, round_id: 529, pick_number: 30 })),
    );
    const section = screen.getByTestId('recorded-pick-log');
    expect(
      within(section).getByTestId('recorded-pick-log-row-30'),
    ).toHaveAttribute('aria-current', 'true');
    for (let n = 1; n <= 30; n++) {
      expect(
        within(section).getByTestId(`recorded-pick-log-row-${n}`),
      ).toBeInTheDocument();
    }
    expect(within(section).queryAllByTestId('data-table-prev')).toHaveLength(0);
    expect(within(section).queryAllByTestId('data-table-next')).toHaveLength(0);
  });
});
