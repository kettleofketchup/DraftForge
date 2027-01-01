import type {
  RosterEntry,
  RosterListView,
  RosterSeatView,
} from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';

import type { BoardRowPlace } from './BoardRow';
import type { BoardRowContext } from './placeOptions';
import type { SeatOccupant } from './RosterSeatTile';

/** What a column needs to render seat tiles and their staff actions. */
export type BoardSeatActions = {
  canChange: boolean;
  cancellingId: number | null;
  occupantOf: (seat: RosterSeatView) => SeatOccupant | null;
  onGrant: (seat: RosterSeatView) => void;
  onRelease: (seat: RosterSeatView) => void;
  onCancelHold: (seat: RosterSeatView) => void;
  onHold: (roster: RosterListView) => void;
};

/** What a column needs to render its rows. */
export type BoardRows = {
  isAdmin: boolean;
  signupOf: (entry: RosterEntry) => EventSignupType | undefined;
  placeFor: (
    entry: RosterEntry,
    context: BoardRowContext,
    rosterKey: string | null,
  ) => BoardRowPlace | undefined;
};
