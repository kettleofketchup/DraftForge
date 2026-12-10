// @vitest-environment jsdom
import { cleanup, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { DraftTopBar } from '../DraftTopBar';
import { HeroDraftPresentationProvider } from '../presentation';
import {
  DEADLOCK_PRESENTATION,
  SYNTHETIC_PRESENTATION,
} from '../presentation/__tests__/fixtures';
import { HeroDraftSchema } from '../schemas';
import type { HeroDraft } from '../types';
import { renderSupported as render } from './supportedDraft';

const player = (pk: number) => ({
  pk,
  username: `player${pk}`,
  nickname: null,
  avatar: null,
});
const team = (id: number, firstPick: boolean) => ({
  id,
  tournament_team: id,
  captain: player(id * 10),
  members: [11, 12, 10, 13, 14, 15, 16].map((pk) => player(pk + (id - 1) * 10)),
  team_name: `Team ${id}`,
  is_first_pick: firstPick,
  is_radiant: firstPick,
  reserve_time_remaining: 90_000,
  is_ready: true,
  is_connected: true,
});
const draft = HeroDraftSchema.parse({
  id: 1,
  game: 1,
  tournament_id: 1,
  state: 'waiting_for_captains',
  roll_winner: null,
  draft_teams: [team(1, true), team(2, false)],
  rounds: [],
  current_round: null,
  created_at: '2026-11-30T00:00:00Z',
  updated_at: '2026-11-30T00:00:00Z',
});

function expectRoster(side: 'a' | 'b', names: string[]) {
  const roster = within(screen.getByTestId(`herodraft-team-${side}`));
  expect(
    roster.getAllByTestId(/-name$/).map((node) => node.textContent),
  ).toEqual(names);
}

afterEach(cleanup);

describe('DraftTopBar roster presentation', () => {
  it('shows captain plus four for Dota and plus five for synthetic, in roster order', () => {
    const { rerender } = render(<DraftTopBar draft={draft} tick={null} />, {
      wrapper: SharedPopoverProvider,
    });
    expectRoster('a', [
      'player10',
      'player11',
      'player12',
      'player13',
      'player14',
    ]);
    expectRoster('b', [
      'player24',
      'player23',
      'player22',
      'player21',
      'player20',
    ]);

    rerender(
      <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
        <DraftTopBar draft={draft} tick={null} />
      </HeroDraftPresentationProvider>,
    );
    expectRoster('a', [
      'player10',
      'player11',
      'player12',
      'player13',
      'player14',
      'player15',
    ]);
    expectRoster('b', [
      'player25',
      'player24',
      'player23',
      'player22',
      'player21',
      'player20',
    ]);
  });

  it('shows six players per team for a Deadlock presentation without hero images', () => {
    const { container } = render(
      <HeroDraftPresentationProvider value={DEADLOCK_PRESENTATION}>
        <DraftTopBar draft={draft} tick={null} />
      </HeroDraftPresentationProvider>,
      { wrapper: SharedPopoverProvider },
    );
    for (const side of ['a', 'b'] as const) {
      expect(
        within(screen.getByTestId(`herodraft-team-${side}`)).getAllByTestId(
          /-name$/,
        ),
      ).toHaveLength(6);
    }
    expect(
      container.querySelectorAll('[data-testid="hero-visual"] img'),
    ).toHaveLength(0);
  });

  it.each([1, 0])(
    'renders only captains at roster limit %s after provider update',
    (limit) => {
      const { rerender } = render(
        <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
          <DraftTopBar draft={draft} tick={null} />
        </HeroDraftPresentationProvider>,
        { wrapper: SharedPopoverProvider },
      );
      rerender(
        <HeroDraftPresentationProvider
          value={{ ...SYNTHETIC_PRESENTATION, rosterDisplayLimit: limit }}
        >
          <DraftTopBar draft={draft} tick={null} />
        </HeroDraftPresentationProvider>,
      );
      expectRoster('a', ['player10']);
      expectRoster('b', ['player20']);
    },
  );

  it('handles empty and missing member lists', () => {
    const withoutMembers: HeroDraft = {
      ...draft,
      draft_teams: [
        { ...draft.draft_teams[0], members: [] },
        { ...draft.draft_teams[1], members: [] },
      ],
    };
    Reflect.deleteProperty(withoutMembers.draft_teams[1], 'members');
    render(<DraftTopBar draft={withoutMembers} tick={null} />, {
      wrapper: SharedPopoverProvider,
    });
    expectRoster('a', ['player10']);
    expectRoster('b', ['player20']);
  });
});
