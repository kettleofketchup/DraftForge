// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { HistoryHeaderBadge, historyHeaderText } from '../HistoryHeaderBadge';
import type { DraftDisplayContext } from '../selection';
import { checkpoint, people, roundFacts, states } from './fixtures';

type HistoryContext = Exclude<DraftDisplayContext, { mode: 'live' }>;

const sixteenRounds = Array.from({ length: 16 }, (_, i) => ({
  ...roundFacts[i % roundFacts.length],
  round_id: 200 + i,
  pick_number: i + 1,
}));

function pinned(changes: Parameters<typeof checkpoint>[1]): HistoryContext {
  return {
    mode: 'pinned',
    checkpoint: checkpoint(7, changes),
    states: states as never,
    people: people as never,
  };
}

afterEach(cleanup);

describe('historyHeaderText', () => {
  it('counts picks from the pinned checkpoint rounds, not the live draft', () => {
    expect(
      historyHeaderText(pinned({ pick_number: 7, rounds: sixteenRounds })),
    ).toBe('Recorded pick 7 of 16');
  });

  it('labels checkpoints without a pick', () => {
    expect(
      historyHeaderText(
        pinned({ kind: 'initialized', pick_number: null, round_id: null }),
      ),
    ).toBe('Recorded checkpoint');
  });

  it('labels loading', () => {
    expect(historyHeaderText({ mode: 'loading' })).toBe('Loading history…');
  });

  it('names the unavailable pick', () => {
    expect(
      historyHeaderText({
        mode: 'unavailable',
        reason: 'unavailable_pre_capture',
        pickNumber: 2,
      }),
    ).toBe('History · Pick 2 not recorded');
  });

  it('falls back when the unavailable pick number is unknown', () => {
    expect(
      historyHeaderText({
        mode: 'unavailable',
        reason: 'not_readable',
        pickNumber: null,
      }),
    ).toBe('History · Not recorded');
  });
});

describe('HistoryHeaderBadge', () => {
  it('renders the mode text under its test id', () => {
    render(
      <HistoryHeaderBadge
        context={pinned({ pick_number: 7, rounds: sixteenRounds })}
      />,
    );
    expect(screen.getByTestId('draft-header-history')).toHaveTextContent(
      'Recorded pick 7 of 16',
    );
    expect(screen.queryByText('Live')).toBeNull();
  });
});
