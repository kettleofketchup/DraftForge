export type EventTabCounts = {
  active: number;
  tentative: number;
  waitlisted: number;
  removed: number;
};

export type EventTabOption = { value: string; label: string };

const STAFF_TABS = new Set(['discord', 'history']);

/** Phone page-nav options; Discord is for staff and channel managers, History staff-only. */
export function eventTabOptions(
  isAdmin: boolean,
  counts: EventTabCounts,
  canManageChannels = false,
): EventTabOption[] {
  return [
    { value: 'details', label: 'Details' },
    { value: 'signups', label: `${counts.active} Signups` },
    ...(counts.tentative > 0
      ? [{ value: 'tentative', label: `${counts.tentative} Tentative` }]
      : []),
    { value: 'waitlist', label: `${counts.waitlisted} Waitlist` },
    ...(counts.removed > 0
      ? [{ value: 'removed', label: `${counts.removed} Removed` }]
      : []),
    ...(isAdmin || canManageChannels
      ? [{ value: 'discord', label: 'Discord' }]
      : []),
    ...(isAdmin ? [{ value: 'history', label: 'History' }] : []),
  ];
}

/** Staff-only tabs fall back to Details for non-staff, except Discord for channel managers. */
export function resolveEventTab(
  tab: string,
  isAdmin: boolean,
  canManageChannels = false,
): string {
  if (tab === 'discord' && canManageChannels) return tab;
  return !isAdmin && STAFF_TABS.has(tab) ? 'details' : tab;
}
