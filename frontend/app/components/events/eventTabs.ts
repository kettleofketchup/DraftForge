import type { RosterView } from './rosters.generated';
import { boardCounts } from './rosters/rosterBoard';
import type { EventType } from './schemas';
import type { SignupPartitions } from './signupPartitions';

export type EventTabCounts = {
  roster: number;
  tentative: number;
  removed: number;
};

export type EventTabOption = { value: string; label: string };

const STAFF_TABS = new Set(['discord', 'history']);
const LEGACY_ROSTER_TABS = new Set(['signups', 'waitlist']);

/** The retired Signups and Waitlist tabs, now the Roster tab. */
export function isLegacyRosterTab(tab: string | undefined): boolean {
  return tab !== undefined && LEGACY_ROSTER_TABS.has(tab);
}

/** Maybe RSVPs get their own tab unless they wait on the fill list. */
export function showMaybeTab(
  event: Partial<Pick<EventType, 'maybe_placement'>>,
): boolean {
  return (event.maybe_placement ?? 'separate') === 'separate';
}

/** Board total once loaded; the signup partitions until then or on error. */
export function rosterTabCount(
  view: RosterView | undefined,
  partitions: Pick<SignupPartitions, 'active' | 'waitlisted'>,
): number {
  if (view) return boardCounts(view).total;
  return partitions.active.length + partitions.waitlisted.length;
}

/** Phone page-nav options; Discord is for staff and channel managers, History staff-only. */
export function eventTabOptions(
  isAdmin: boolean,
  counts: EventTabCounts,
  canManageChannels = false,
  opts: { showMaybe: boolean } = { showMaybe: true },
): EventTabOption[] {
  return [
    { value: 'details', label: 'Details' },
    { value: 'roster', label: `${counts.roster} Roster` },
    ...(opts.showMaybe && counts.tentative > 0
      ? [{ value: 'tentative', label: `${counts.tentative} Maybe` }]
      : []),
    ...(counts.removed > 0
      ? [{ value: 'removed', label: `${counts.removed} Removed` }]
      : []),
    ...(isAdmin || canManageChannels
      ? [{ value: 'discord', label: 'Discord' }]
      : []),
    ...(isAdmin ? [{ value: 'history', label: 'History' }] : []),
  ];
}

/** Old Signups/Waitlist links land on Roster; staff-only tabs fall back to Details for non-staff, except Discord for channel managers. */
export function resolveEventTab(
  tab: string,
  isAdmin: boolean,
  canManageChannels = false,
): string {
  if (isLegacyRosterTab(tab)) return 'roster';
  if (tab === 'discord' && canManageChannels) return tab;
  return !isAdmin && STAFF_TABS.has(tab) ? 'details' : tab;
}
