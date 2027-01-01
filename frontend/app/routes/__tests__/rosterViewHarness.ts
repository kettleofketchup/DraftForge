import { fireEvent, screen } from '@testing-library/react';

import type {
  RosterEntry,
  RosterView,
} from '~/components/events/rosters.generated';
import {
  makeEntry,
  makeRoster,
  makeView,
} from '~/components/events/rosters/__tests__/rosterBoardFixtures';
import { isRemovedSignup } from '~/components/events/signupPartitions';

type SignupLike = {
  id: number;
  user: number;
  status: string;
  holds_seat?: boolean | null;
  commitment?: string | null;
  placement?: string | null;
  fill_tier?: number | null;
  signed_up_at?: string | null;
};

function entryOf(signup: SignupLike): RosterEntry {
  return makeEntry({
    signup: signup.id,
    user: signup.user,
    status: signup.status,
    commitment: signup.commitment ?? 'main',
    fill_tier: signup.fill_tier ?? null,
    signed_up_at: signup.signed_up_at ?? null,
    placed_at: null,
  });
}

/** The roster view the server would build for a harness's signups, on one roster. */
export function rosterViewFor(signups: SignupLike[]): RosterView {
  const active = signups.filter(
    (s) => !isRemovedSignup(s.status) && s.status !== 'tentative',
  );
  const held = (placement: string) =>
    active.filter((s) => s.placement === placement).map(entryOf);
  const placed = active.filter(
    (s) => s.placement !== 'awaiting_sort' && s.placement !== 'out_of_range',
  );
  return makeView({
    rosters: [
      makeRoster({
        key: 'main',
        name: 'Sign Ups',
        main: placed.filter((s) => s.holds_seat).map(entryOf),
        fill: placed
          .filter((s) => !s.holds_seat && s.status === 'waitlisted')
          .map(entryOf),
      }),
    ],
    awaiting_sort: held('awaiting_sort'),
    out_of_range: held('out_of_range'),
  });
}

/** Opens a board row's overflow menu (Radix opens on pointer down). */
export async function openRowMenu(signupId: number): Promise<void> {
  fireEvent.pointerDown(
    await screen.findByTestId(`board-row-menu-${signupId}`),
    { button: 0, ctrlKey: false },
  );
}
