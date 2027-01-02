import type {
  RosterEntry,
  RosterListView,
  RosterSeatView,
  RosterView,
} from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';

export type FillTier = {
  tier: number;
  entries: { entry: RosterEntry; rank: number }[];
};

export type PriorityGroup = {
  groupKey: string;
  heading: string;
  color: number;
  seats: RosterSeatView[];
  entries: RosterEntry[];
};

export type BoardCounts = {
  total: number;
  perRoster: Record<string, { main: number; fill: number }>;
  awaiting: number;
  outOfRange: number;
};

export function groupFillByTier(fill: RosterEntry[]): {
  showHeadings: boolean;
  tiers: FillTier[];
} {
  const tiers: FillTier[] = [];
  const byTier = new Map<number, FillTier>();
  fill.forEach((entry, index) => {
    const tier = entry.fill_tier ?? 0;
    let group = byTier.get(tier);
    if (!group) {
      group = { tier, entries: [] };
      byTier.set(tier, group);
      tiers.push(group);
    }
    group.entries.push({ entry, rank: index + 1 });
  });
  return { showHeadings: tiers.length > 1, tiers };
}

export function hasPrioritySeats(roster: RosterListView): boolean {
  return roster.seats.some((seat) => seat.kind === 'priority');
}

export function priorityGroups(roster: RosterListView): PriorityGroup[] {
  const groups: PriorityGroup[] = [];
  const byKey = new Map<string, PriorityGroup>();
  for (const seat of roster.seats) {
    if (seat.kind !== 'priority') continue;
    const groupKey = seat.role_id || 'none';
    let group = byKey.get(groupKey);
    if (!group) {
      group = { groupKey, heading: '', color: 0, seats: [], entries: [] };
      byKey.set(groupKey, group);
      groups.push(group);
    }
    group.seats.push(seat);
  }

  const used = new Set<string>();
  groups.forEach((group, index) => {
    const named = group.seats.find((seat) => seat.role_name);
    const labelled = group.seats.find((seat) => seat.label);
    const fallback = `Priority ${index + 1}`;
    let heading = named?.role_name || labelled?.label || fallback;
    if (used.has(heading)) heading = fallback;
    used.add(heading);
    group.heading = heading;
    group.color = named?.role_color ?? group.seats[0].role_color;
  });

  for (const entry of roster.main) {
    if (entry.seat_kind !== 'priority') continue;
    const seat = roster.seats.find((s) => s.signup === entry.signup);
    if (!seat || seat.kind !== 'priority') continue;
    byKey.get(seat.role_id || 'none')?.entries.push(entry);
  }
  return groups;
}

export function mainEntries(
  roster: RosterListView,
  hasPriority: boolean,
): RosterEntry[] {
  if (!hasPriority) return roster.main;
  return roster.main.filter((entry) => entry.seat_kind !== 'priority');
}

export function mainSeatTiles(
  roster: RosterListView,
  hasPriority: boolean,
): RosterSeatView[] {
  if (!hasPriority) return roster.seats;
  return roster.seats.filter((seat) => seat.kind !== 'priority');
}

export function joinEntries(
  view: RosterView,
  signups: EventSignupType[],
): Map<number, EventSignupType> {
  const wanted = new Set<number>();
  for (const roster of view.rosters) {
    for (const entry of roster.main) wanted.add(entry.signup);
    for (const entry of roster.fill) wanted.add(entry.signup);
  }
  for (const entry of view.awaiting_sort) wanted.add(entry.signup);
  for (const entry of view.out_of_range) wanted.add(entry.signup);

  const out = new Map<number, EventSignupType>();
  for (const signup of signups) {
    if (wanted.has(signup.id)) out.set(signup.id, signup);
  }
  return out;
}

export function boardCounts(view: RosterView): BoardCounts {
  const perRoster: BoardCounts['perRoster'] = {};
  let total = 0;
  for (const roster of view.rosters) {
    perRoster[roster.key] = {
      main: roster.main.length,
      fill: roster.fill.length,
    };
    total += roster.main.length + roster.fill.length;
  }
  const awaiting = view.awaiting_sort.length;
  const outOfRange = view.out_of_range.length;
  return {
    total: total + awaiting + outOfRange,
    perRoster,
    awaiting,
    outOfRange,
  };
}

export function rosterHeading(
  roster: RosterListView,
  rosterCount: number,
): string {
  return rosterCount === 1 ? 'Sign Ups' : roster.name;
}

export function rosterCapacityLabel(
  roster: RosterListView,
  seated: number,
): string {
  if (roster.capacity === null) return `${seated} · unlimited`;
  return `${seated}/${roster.capacity} · ${roster.open_seats ?? 0} open`;
}
