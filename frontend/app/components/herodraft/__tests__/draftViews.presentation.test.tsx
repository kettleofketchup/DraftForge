// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { CompletedDraftView } from '../CompletedDraftView';
import { DraftPanel } from '../DraftPanel';
import { HeroDraftHistoryModal } from '../HeroDraftHistoryModal';
import { HeroDraftPresentationProvider } from '../presentation';
import {
  DEADLOCK_ASSET_BASE,
  DEADLOCK_PRESENTATION,
  SYNTHETIC_PRESENTATION,
} from '../presentation/__tests__/fixtures';
import type { DraftTeam, HeroDraft, HeroDraftRound } from '../types';

vi.mock('~/components/player', () => ({
  PlayerPopover: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

afterEach(cleanup);

const team = (id: number, radiant: boolean): DraftTeam => ({
  id,
  tournament_team: id,
  captain: null,
  team_name: `Squad ${id}`,
  members: [],
  is_radiant: radiant,
  is_first_pick: !radiant,
  reserve_time_remaining: 5000,
  is_ready: true,
  is_connected: true,
});
const round = (
  number: number,
  heroId: number | null = 1,
  teamId = 1,
): HeroDraftRound => ({
  id: number,
  round_number: number,
  hero_id: heroId,
  draft_team: teamId,
  action_type: 'pick',
  state: 'completed',
  grace_time_ms: 30000,
  started_at: null,
  completed_at: null,
  team_name: null,
});
const draft = (rounds: HeroDraftRound[]): HeroDraft => ({
  id: 1,
  game: 1,
  state: 'completed',
  roll_winner: null,
  draft_teams: [team(1, true), team(2, false)],
  rounds,
  current_round: null,
  timer_enabled: true,
  created_at: '2026-11-30T00:00:00Z',
  updated_at: '2026-11-30T00:00:00Z',
});
function renderScoped(children: ReactNode) {
  return render(
    <HeroDraftPresentationProvider value={SYNTHETIC_PRESENTATION}>
      <TooltipProvider>{children}</TooltipProvider>
    </HeroDraftPresentationProvider>,
  );
}
function history(rounds: HeroDraftRound[]) {
  return (
    <HeroDraftHistoryModal
      open
      onOpenChange={() => {}}
      rounds={rounds}
      draftTeams={draft([]).draft_teams}
    />
  );
}

describe('scoped draft result presentation', () => {
  it('timeline_history_and_completion_share_catalog', () => {
    const rounds = [
      round(6),
      round(2, 9001),
      round(4),
      round(1),
      round(5),
      round(3),
    ];
    const view = renderScoped(
      <DraftPanel draft={draft(rounds)} currentRound={null} />,
    );
    expect(screen.getAllByAltText('Synthetic One')).toHaveLength(5);
    expect(screen.getAllByAltText('Synthetic One')[0].getAttribute('src')).toBe(
      '/synthetic-one-portrait.png',
    );
    expect(screen.getByAltText('Synthetic Other')).toHaveAttribute(
      'src',
      '/synthetic-other-portrait.png',
    );
    expect(view.container.innerHTML).not.toContain('steamstatic');
    view.unmount();

    const completed = renderScoped(
      <CompletedDraftView draft={draft(rounds)} />,
    );
    const picks = within(screen.getByTestId('completed-draft-radiant'));
    expect(picks.getAllByTestId(/completed-draft-radiant-pick-/)).toHaveLength(
      6,
    );
    expect(picks.getAllByAltText('Synthetic One')[0]).toHaveAttribute(
      'src',
      '/synthetic-one-icon.png',
    );
    expect(picks.getByAltText('Synthetic Other')).toHaveAttribute(
      'src',
      '/synthetic-other-icon.png',
    );
    completed.unmount();

    renderScoped(history(rounds));
    expect(screen.getByText('Pick 1: Synthetic One')).toBeInTheDocument();
    expect(screen.getByText('Pick 2: Synthetic Other')).toBeInTheDocument();
    expect(
      within(screen.getByRole('dialog'))
        .getAllByAltText('')
        .map((image) => image.getAttribute('src')),
    ).toEqual([
      '/synthetic-one-icon.png',
      '/synthetic-other-icon.png',
      ...Array(4).fill('/synthetic-one-icon.png'),
    ]);
  });

  it('preserves_surface_specific_null_and_unknown_fallbacks_without_dota_leaks', () => {
    const rounds = [round(1, null), round(2, 2), round(3, 99999)];
    const timeline = renderScoped(
      <DraftPanel draft={draft(rounds)} currentRound={null} />,
    );
    expect(timeline.container.querySelectorAll('img')).toHaveLength(0);
    expect(timeline.container.textContent).not.toMatch(/Unknown|Axe/);
    timeline.unmount();

    const completed = renderScoped(
      <CompletedDraftView draft={draft(rounds)} />,
    );
    const picks = within(screen.getByTestId('completed-draft-radiant'));
    expect(
      picks.getByTestId('completed-draft-radiant-pick-0').querySelector('img'),
    ).toBeNull();
    expect(
      picks.getByTestId('completed-draft-radiant-pick-0'),
    ).toHaveTextContent('?');
    expect(
      picks.getByTestId('completed-draft-radiant-pick-0').parentElement,
    ).toHaveAttribute('title', 'Unknown');
    for (const index of [1, 2]) {
      const slot = picks.getByTestId(`completed-draft-radiant-pick-${index}`);
      expect(within(slot).getByRole('img', { name: 'Unknown Hero' })).toBe(
        within(slot).getByTestId('hero-name-tile'),
      );
      expect(slot.querySelector('img')).toBeNull();
    }
    expect(completed.container.innerHTML).not.toContain('steamstatic');
    expect(completed.container.innerHTML).not.toContain('placeholder-hero');
    completed.unmount();

    renderScoped(history(rounds));
    expect(screen.getByText('Pick 1: —')).toBeInTheDocument();
    expect(screen.getByText('Pick 2: Unknown Hero')).toBeInTheDocument();
    expect(screen.getByText('Pick 3: Unknown Hero')).toBeInTheDocument();
    const dialog = screen.getByRole('dialog');
    expect(dialog.querySelectorAll('img')).toHaveLength(0);
    expect(
      [...dialog.querySelectorAll('[data-testid="hero-name-tile"]')].map(
        (tile) => tile.textContent,
      ),
    ).toEqual(['?', '?']);
  });

  it('renders Deadlock portraits and icons on every result surface', () => {
    const rounds = [round(1, 1), round(2, 2), round(3, 3, 2)];
    const scoped = (children: ReactNode) =>
      render(
        <HeroDraftPresentationProvider value={DEADLOCK_PRESENTATION}>
          <TooltipProvider>{children}</TooltipProvider>
        </HeroDraftPresentationProvider>,
      );
    const heroImages = (root: ParentNode) =>
      [
        ...root.querySelectorAll<HTMLImageElement>(
          '[data-testid="hero-visual"] img',
        ),
      ].map((img) => img.getAttribute('src'));

    const timeline = scoped(
      <DraftPanel draft={draft(rounds)} currentRound={null} />,
    );
    expect(
      within(screen.getByTestId('herodraft-round-1-hero')).getByRole('img', {
        name: 'Nurse Harrow',
      }),
    ).toHaveAttribute('src', `${DEADLOCK_ASSET_BASE}/test_hero_1_card.webp`);
    expect(heroImages(timeline.container)).toEqual(
      [1, 2, 3].map((id) => `${DEADLOCK_ASSET_BASE}/test_hero_${id}_card.webp`),
    );
    for (const img of timeline.container.querySelectorAll('img')) {
      fireEvent.error(img);
    }
    expect(
      screen.getAllByTestId('hero-name-tile').map((tile) => tile.textContent),
    ).toEqual(['Nurse Harrow', 'Deadman Danny', 'Vyper']);
    timeline.unmount();

    const completed = scoped(<CompletedDraftView draft={draft(rounds)} />);
    expect(
      within(screen.getByTestId('completed-draft-radiant-pick-1')).getByRole(
        'img',
        { name: 'Deadman Danny' },
      ),
    ).toHaveAttribute('src', `${DEADLOCK_ASSET_BASE}/test_hero_2_sm.webp`);
    expect(
      within(screen.getByTestId('completed-draft-radiant')).getByText('Side A'),
    ).toHaveClass('text-side-first');
    expect(
      within(screen.getByTestId('completed-draft-dire')).getByText('Side B'),
    ).toHaveClass('text-side-second');
    expect(heroImages(completed.container)).toHaveLength(3);
    completed.unmount();

    scoped(history(rounds));
    const dialog = screen.getByRole('dialog');
    expect(screen.getByText('Pick 3: Vyper')).toBeInTheDocument();
    expect(heroImages(dialog)).toEqual(
      [1, 2, 3].map((id) => `${DEADLOCK_ASSET_BASE}/test_hero_${id}_sm.webp`),
    );
  });

  it('timeline_side_labels_keep_first_pick_order', () => {
    renderScoped(
      <DraftPanel
        draft={draft([round(3), round(1, 1, 2), round(2)])}
        currentRound={null}
      />,
    );
    const panel = screen.getByTestId('herodraft-panel');
    const headers = within(panel).getAllByRole('heading');
    expect(headers.map((header) => header.textContent)).toEqual([
      'TEAM B',
      'TEAM A',
    ]);
    headers.forEach((header) =>
      expect(header).toHaveClass('text-muted-foreground'),
    );
    expect(
      [...panel.querySelectorAll('[data-round-state]')].map((row) =>
        row.getAttribute('data-testid'),
      ),
    ).toEqual(['herodraft-round-1', 'herodraft-round-2', 'herodraft-round-3']);
    const row = screen.getByTestId('herodraft-round-1');
    expect(row.firstElementChild).toContainElement(
      screen.getByTestId('herodraft-round-1-hero'),
    );
  });

  it('completed_side_labels_keep_radiant_left', () => {
    renderScoped(
      <CompletedDraftView draft={draft([round(2), round(1, 9001, 2)])} />,
    );
    const radiant = screen.getByTestId('completed-draft-radiant');
    const dire = screen.getByTestId('completed-draft-dire');
    expect(radiant.nextElementSibling).toBe(dire);
    expect(within(radiant).getByText('Team A')).toHaveClass(
      'text-muted-foreground',
    );
    expect(within(dire).getByText('Team B')).toHaveClass(
      'text-muted-foreground',
    );
    expect(radiant).toHaveClass('bg-muted', 'border-border');
    expect(dire).toHaveClass('bg-muted', 'border-border');
    expect(within(radiant).getByText('Squad 1')).toBeInTheDocument();
    expect(within(dire).getByText('Squad 2')).toBeInTheDocument();
  });

  it('history_keeps_round_number_order', () => {
    renderScoped(history([round(3, 1, 2), round(1, 9001), round(2, 1, 2)]));
    expect(
      screen.getAllByText(/^Pick \d:/).map((row) => row.textContent),
    ).toEqual([
      'Pick 1: Synthetic Other',
      'Pick 2: Synthetic One',
      'Pick 3: Synthetic One',
    ]);
  });
});
