// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { EventSignupType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/components/user/types';
import { RosterSeatTile } from '../RosterSeatTile';

const HELD = { id: 7, kind: 'held' as const, label: '', signup: null };
const CAPTAIN = { id: 8, kind: 'captain' as const, label: '', signup: 20 };

function tile(props: Partial<Parameters<typeof RosterSeatTile>[0]> = {}) {
  const handlers = {
    onGrant: vi.fn(),
    onRelease: vi.fn(),
    onCancelHold: vi.fn(),
  };
  render(
    <TooltipProvider>
      <ul>
        <RosterSeatTile
          seat={HELD}
          occupant={null}
          canChange
          cancelling={false}
          {...handlers}
          {...props}
        />
      </ul>
    </TooltipProvider>,
  );
  return handlers;
}

describe('RosterSeatTile', () => {
  it('shows an open hold with its note, Grant and a labelled cancel', () => {
    const { onGrant, onCancelHold } = tile({ note: 'Returning coach' });
    expect(screen.getByTestId('roster-seat-chip-7').textContent).toMatch(
      /Held.*Open/,
    );
    expect(screen.getByText('for Returning coach')).toBeTruthy();
    fireEvent.click(screen.getByTestId('roster-seat-grant-7'));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel hold' }));
    expect(onGrant).toHaveBeenCalledOnce();
    expect(onCancelHold).toHaveBeenCalledOnce();
    expect(screen.queryByTestId('roster-seat-release-7')).toBeNull();
  });

  it('keeps a noted hold at the fixed tile height with the note on one line', () => {
    const note = 'Returning coach who asked for a seat well ahead of time';
    tile({ note });
    expect(screen.getByTestId('roster-seat-tile-7')).toHaveClass('h-16');
    const noteEl = screen.getByTestId('roster-seat-note-7');
    expect(noteEl).toHaveClass('truncate');
    expect(noteEl).toHaveAttribute('title', note);
  });

  it('shows the occupant and Release on a filled seat', () => {
    const { onRelease } = tile({
      seat: CAPTAIN,
      occupant: {
        signup: { id: 20, user: 5 } as EventSignupType,
        user: { pk: 5, username: 'alice' } as UserType,
      },
    });
    expect(screen.getByTestId('roster-seat-chip-8').textContent).toMatch(
      /Captain.*alice/,
    );
    expect(screen.queryByText('Open')).toBeNull();
    fireEvent.click(
      screen.getByRole('button', { name: 'Release Captain seat' }),
    );
    expect(onRelease).toHaveBeenCalledOnce();
    expect(screen.queryByTestId('roster-seat-grant-8')).toBeNull();
    expect(screen.queryByTestId('roster-seat-cancel-8')).toBeNull();
  });

  it('has no actions when seats cannot change', () => {
    tile({ canChange: false });
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });
});
