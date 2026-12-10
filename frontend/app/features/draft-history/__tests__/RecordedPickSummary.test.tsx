// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { RecordedPickSummary } from '../RecordedPickSummary';
import {
  checkpoint,
  legacyCheckpoint,
  pageCheckpoint,
  pinnedContext,
  recordedPool,
  roundFacts,
} from './fixtures';

afterEach(cleanup);

describe('RecordedPickSummary', () => {
  it('shows the pick, phase, team, captain, picked player and recorded rating', () => {
    render(<RecordedPickSummary context={pinnedContext()} />);
    const summary = screen.getByTestId('recorded-pick-summary');
    expect(summary).toHaveTextContent('Pick 2 · Phase 1');
    expect(summary).toHaveTextContent(
      'south_captain picked south_member for Team South',
    );
    expect(summary).toHaveTextContent('Recorded draft MMR 2,500');
    expect(summary).not.toHaveTextContent('Won tie roll');
  });

  it('marks a pick whose team won a tie roll', () => {
    const rounds = roundFacts.map((r) =>
      r.round_id === 102 ? { ...r, was_tie: true } : { ...r },
    );
    render(
      <RecordedPickSummary
        context={pinnedContext(checkpoint(2, { rounds }))}
      />,
    );
    expect(screen.getByTestId('recorded-pick-summary')).toHaveTextContent(
      'Won tie roll',
    );
  });

  it('shows N/A for a draft without a league', () => {
    const cp = checkpoint(2, {
      available_pool: {
        ...recordedPool('before_pick', [{ user_id: 21, draft_mmr: 0 }]),
        rating_context: {
          organization_id: null,
          league_id: null,
          game_type: 1,
        },
      },
    });
    render(<RecordedPickSummary context={pinnedContext(cp)} />);
    expect(screen.getByTestId('recorded-pick-summary')).toHaveTextContent(
      'Recorded draft MMR N/A',
    );
  });

  it('omits the rating when the pool was not recorded or is still loading', () => {
    for (const cp of [legacyCheckpoint(2), pageCheckpoint(checkpoint(2))]) {
      render(<RecordedPickSummary context={pinnedContext(cp)} />);
      const summary = screen.getByTestId('recorded-pick-summary');
      expect(summary).toHaveTextContent(
        'south_captain picked south_member for Team South',
      );
      expect(summary).not.toHaveTextContent('Recorded draft MMR');
      cleanup();
    }
  });

  it('names a deleted picked player by pk', () => {
    const cp = checkpoint(2, {
      choice_id: 9500,
      available_pool: recordedPool('before_pick', [
        { user_id: 9500, draft_mmr: 3100 },
      ]),
    });
    render(<RecordedPickSummary context={pinnedContext(cp)} />);
    expect(screen.getByTestId('recorded-pick-summary')).toHaveTextContent(
      'south_captain picked Player #9500 for Team South',
    );
  });

  it('describes a checkpoint that is not a pick by its kind', () => {
    const cp = checkpoint(1, {
      kind: 'initialized',
      picker_id: null,
      choice_id: null,
      available_pool: recordedPool('at_checkpoint'),
    });
    render(<RecordedPickSummary context={pinnedContext(cp)} />);
    const summary = screen.getByTestId('recorded-pick-summary');
    expect(summary).toHaveTextContent('Draft started');
    expect(summary).not.toHaveTextContent('picked');
  });
});
