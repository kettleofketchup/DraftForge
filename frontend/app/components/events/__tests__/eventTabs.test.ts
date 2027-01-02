import { describe, expect, it } from 'vitest';

import {
  makeEntry,
  makeRoster,
  makeSignup,
  makeView,
} from '~/components/events/rosters/__tests__/rosterBoardFixtures';

import {
  eventTabOptions,
  isLegacyRosterTab,
  resolveEventTab,
  rosterTabCount,
  showMaybeTab,
} from '../eventTabs';

const COUNTS = { roster: 12, tentative: 0, removed: 2 };
const SHOW = { showMaybe: true };

describe('eventTabOptions', () => {
  it('adds History after Discord for staff', () => {
    expect(eventTabOptions(true, COUNTS, false, SHOW)).toEqual([
      { value: 'details', label: 'Details' },
      { value: 'roster', label: '12 Roster' },
      { value: 'removed', label: '2 Removed' },
      { value: 'discord', label: 'Discord' },
      { value: 'history', label: 'History' },
    ]);
  });

  it('offers no Signups or Waitlist tab', () => {
    const values = eventTabOptions(
      true,
      { ...COUNTS, tentative: 3 },
      true,
      SHOW,
    ).map((o) => o.value);
    expect(values).not.toContain('signups');
    expect(values).not.toContain('waitlist');
  });

  it('never offers Discord or History to members', () => {
    const values = eventTabOptions(false, COUNTS, false, SHOW).map(
      (o) => o.value,
    );
    expect(values).not.toContain('history');
    expect(values).not.toContain('discord');
  });

  it('offers Discord but not History to channel managers', () => {
    const values = eventTabOptions(false, COUNTS, true, SHOW).map(
      (o) => o.value,
    );
    expect(values).toContain('discord');
    expect(values).not.toContain('history');
  });

  it('shows Maybe and Removed only when they have rows', () => {
    const options = eventTabOptions(
      false,
      { roster: 0, tentative: 2, removed: 0 },
      false,
      SHOW,
    );
    expect(options).toEqual([
      { value: 'details', label: 'Details' },
      { value: 'roster', label: '0 Roster' },
      { value: 'tentative', label: '2 Maybe' },
    ]);
  });

  it('hides Maybe when Maybe RSVPs join the fill list', () => {
    const values = eventTabOptions(
      false,
      { roster: 1, tentative: 2, removed: 0 },
      false,
      { showMaybe: false },
    ).map((o) => o.value);
    expect(values).toEqual(['details', 'roster']);
  });
});

describe('showMaybeTab', () => {
  it('shows the Maybe tab under separate and by default', () => {
    expect(showMaybeTab({ maybe_placement: 'separate' })).toBe(true);
    expect(showMaybeTab({ maybe_placement: undefined })).toBe(true);
    expect(showMaybeTab({})).toBe(true);
  });

  it('hides it under fill_list', () => {
    expect(showMaybeTab({ maybe_placement: 'fill_list' })).toBe(false);
  });
});

describe('rosterTabCount', () => {
  const partitions = {
    active: Array.from({ length: 3 }, () => makeSignup(makeEntry())),
    waitlisted: Array.from({ length: 2 }, () => makeSignup(makeEntry())),
  };

  it('counts every board entry, held rows included', () => {
    const view = makeView({
      rosters: [
        makeRoster({ main: [makeEntry(), makeEntry()], fill: [makeEntry()] }),
        makeRoster({ key: 'lower', name: 'Lower', fill: [makeEntry()] }),
      ],
      awaiting_sort: [makeEntry()],
      out_of_range: [makeEntry(), makeEntry()],
    });
    expect(rosterTabCount(view, partitions)).toBe(7);
  });

  it('falls back to the signup partitions without a view', () => {
    expect(rosterTabCount(undefined, partitions)).toBe(5);
  });
});

describe('resolveEventTab', () => {
  it.each([false, true])(
    'sends the old Signups and Waitlist tabs to roster (staff=%s)',
    (isAdmin) => {
      expect(resolveEventTab('signups', isAdmin)).toBe('roster');
      expect(resolveEventTab('waitlist', isAdmin)).toBe('roster');
      expect(resolveEventTab('signups', isAdmin, true)).toBe('roster');
    },
  );

  it('sends non-staff on the history tab to details', () => {
    expect(resolveEventTab('history', false)).toBe('details');
  });

  it('sends non-staff on the Discord tab to details', () => {
    expect(resolveEventTab('discord', false)).toBe('details');
  });

  it('keeps Discord, not History, for channel managers', () => {
    expect(resolveEventTab('discord', false, true)).toBe('discord');
    expect(resolveEventTab('history', false, true)).toBe('details');
  });

  it('keeps history for staff', () => {
    expect(resolveEventTab('history', true)).toBe('history');
  });

  it('leaves other tabs alone', () => {
    for (const tab of ['details', 'roster', 'tentative', 'removed']) {
      expect(resolveEventTab(tab, false)).toBe(tab);
      expect(resolveEventTab(tab, true)).toBe(tab);
    }
    expect(resolveEventTab('discord', true)).toBe('discord');
  });
});

describe('isLegacyRosterTab', () => {
  it('matches only the retired tab names', () => {
    expect(isLegacyRosterTab('signups')).toBe(true);
    expect(isLegacyRosterTab('waitlist')).toBe(true);
    expect(isLegacyRosterTab('roster')).toBe(false);
    expect(isLegacyRosterTab(undefined)).toBe(false);
  });
});
