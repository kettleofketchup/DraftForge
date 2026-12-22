// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MmrApprovalModal } from '~/components/events/MmrApprovalModal';
import type { EventSignupType } from '~/components/events/schemas';
import { GAME_TYPE } from '~/components/game/constants';
import { TooltipProvider } from '~/components/ui/tooltip';
import { resetGameType, withGameType } from '~/test-utils/gameType';

const post = vi.hoisted(() => vi.fn());

vi.mock('~/components/api/axios', () => ({ default: { post } }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('~/components/ui/shared-popover-context', () => ({
  useSharedPopoverActions: () => ({
    showPlayerPopover: vi.fn(),
    hidePopover: vi.fn(),
    openPlayerModal: vi.fn(),
    openTeamModal: vi.fn(),
  }),
}));
vi.mock('~/features/league-stats/queries', () => ({
  usePlayerLeagueSummary: () => ({
    data: undefined,
    isLoading: false,
    isError: false,
  }),
}));

const RANK = 'https://cdn.example.com/rank.png';
const CUP = 'https://cdn.example.com/cup.png';

function signup(
  profile: Partial<NonNullable<EventSignupType['dota_profile']>>,
): EventSignupType {
  return {
    id: 7,
    event: 11,
    user: 5,
    username: 'player',
    user_avatar: null,
    user_data: null,
    org_user_mmr: null,
    suggested_mmr: 3200,
    suggested_mmr_range: null,
    suggested_mmr_range_source: 'fallback',
    self_reported_rank: null,
    self_reported_rank_date: null,
    dota_profile: {
      positions: {
        pos_1: true,
        pos_2: false,
        pos_3: false,
        pos_4: false,
        pos_5: false,
      },
      rank_status: 'previous',
      rank_medal: 'Legend',
      mmr: null,
      rank_screenshot: RANK,
      battlecup_screenshot: null,
      battle_cup_tier: null,
      rank_proof_validated_at: null,
      battlecup_proof_validated_at: null,
      ...profile,
    },
  } as EventSignupType;
}

function renderModal(s: EventSignupType, orgId: number | null = 3) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MmrApprovalModal
          signup={s}
          open
          orgId={orgId}
          onOpenChange={() => {}}
          onApprove={vi.fn().mockResolvedValue(true)}
        />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  post.mockReset();
  post.mockResolvedValue({
    data: {
      mmr: null,
      rank_medal: '2026-12-21T00:00:00Z',
      battlecup_tier: null,
    },
  });
  withGameType(GAME_TYPE.DOTA2);
});
afterEach(resetGameType);

describe('MmrApprovalModal proof actions', () => {
  it('validates rank proof through the org endpoint', async () => {
    renderModal(signup({}));
    expect(screen.getByTestId('proof-rank_medal-status')).toHaveTextContent(
      'Not validated',
    );
    expect(screen.getByAltText('rank proof screenshot')).toHaveAttribute(
      'src',
      RANK,
    );
    await act(async () => {
      fireEvent.click(screen.getByTestId('proof-rank_medal-validate'));
    });
    expect(post).toHaveBeenCalledWith('/organizations/3/members/5/proof/', {
      metric: 'rank_medal',
      valid: true,
      event_id: 11,
      screenshot: RANK,
    });
  });

  it('shows no proof panel without a screenshot', () => {
    renderModal(signup({ rank_screenshot: null }));
    expect(screen.queryByTestId('proof-panel')).toBeNull();
  });

  it('validates battle cup proof and offers invalidation once validated', async () => {
    renderModal(
      signup({
        rank_status: 'never',
        rank_screenshot: null,
        battlecup_screenshot: CUP,
        battle_cup_tier: 4,
        battlecup_proof_validated_at: '2026-12-01T00:00:00Z',
      }),
    );
    expect(screen.getByTestId('proof-battlecup_tier-status')).toHaveTextContent(
      'Validated',
    );
    await act(async () => {
      fireEvent.click(screen.getByTestId('proof-battlecup_tier-invalidate'));
    });
    expect(post).toHaveBeenCalledWith('/organizations/3/members/5/proof/', {
      metric: 'battlecup_tier',
      valid: false,
      event_id: 11,
      screenshot: CUP,
    });
    expect(
      screen.getByTestId('proof-battlecup_tier-validate'),
    ).toHaveTextContent('Revalidate battle cup proof');
  });

  it('hides proof actions without an org', () => {
    renderModal(signup({}), null);
    expect(screen.queryByTestId('proof-panel')).toBeNull();
    expect(screen.getByAltText('Rank verification screenshot')).toBeTruthy();
  });

  it('hides proof actions on non-Dota events', () => {
    withGameType(GAME_TYPE.DEADLOCK);
    renderModal(signup({}));
    expect(screen.queryByTestId('proof-panel')).toBeNull();
  });
});
