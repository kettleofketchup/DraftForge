import { useMemo } from 'react';
import type {
  DraftTeam,
  HeroDraft,
  HeroDraftTick,
} from '~/components/herodraft/types';
import {
  isTimerEnabled,
  useDraftCountdown,
} from '~/components/herodraft/useDraftCountdown';
import { PlayerPopover } from '~/components/player';
import { brandBg } from '~/components/ui/buttons/styles';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types.d';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import { heroDraftSelectors, useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import { useHeroDraftPresentation } from './presentation';

interface DraftTopBarProps {
  draft: HeroDraft;
  tick: HeroDraftTick | null;
}

function formatTime(ms: number): string {
  // Round-to-nearest so each integer second displays for a full 1s window
  // centered on it (e.g. "0:30" shows for ms in [29500, 30500]). Math.floor
  // would only show 30 for the single ms at the round start, then flip
  // immediately to 29 — visually jittery for low-precision countdowns.
  const totalSeconds = Math.max(0, Math.round(ms / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}

// Animation thresholds (ms). Grace pulses red↔yellow when low; the active
// team's reserve pulses red↔white once grace is exhausted AND the reserve
// is in the danger zone.
const GRACE_URGENT_MS = 10_000;
const RESERVE_CRITICAL_MS = 30_000;

/**
 * Convert draft captain data to UserType for PlayerPopover compatibility
 */
function captainToUser(captain: {
  pk: number;
  username: string | null;
  nickname: string | null;
  avatar: string | null;
  avatarUrl?: string | null;
  discordId?: string | null;
}): UserType {
  return {
    pk: captain.pk,
    username: captain.username,
    nickname: captain.nickname,
    avatar: captain.avatar,
    avatarUrl: captain.avatarUrl ?? undefined,
    discordId: captain.discordId ?? undefined,
  };
}

export function DraftTopBar({ draft, tick }: DraftTopBarProps) {
  const { rosterDisplayLimit } = useHeroDraftPresentation();
  const memberDisplayLimit = Math.max(0, rosterDisplayLimit - 1);
  // Get current user and isMyTurn from stores
  const { currentUser } = useUserStore();
  const isMyTurn = useHeroDraftStore((state) =>
    heroDraftSelectors.isMyTurn(state, currentUser?.pk),
  );

  // Order teams: first pick on left (teamA), second pick on right (teamB)
  // Falls back to array order when is_first_pick is null (pre-coin-flip)
  const [teamA, teamB] = useMemo(() => {
    const teams = draft.draft_teams ?? [];
    const first = teams.find((t) => t.is_first_pick === true);
    const second = teams.find((t) => t.is_first_pick === false);
    if (first && second) return [first, second];
    return [teams[0] ?? null, teams[1] ?? null];
  }, [draft.draft_teams]);

  // Derive active team from tick first, then fall back to state
  // This prevents race conditions where state updates but tick hasn't arrived yet
  const currentRoundIndex = draft.current_round;
  const currentRound =
    currentRoundIndex !== null ? draft.rounds[currentRoundIndex] : null;

  // Only show picking indicator during drafting state
  const activeTeamId =
    draft.state === 'drafting'
      ? (tick?.active_team_id ?? currentRound?.draft_team ?? null)
      : null;

  const timerEnabled = isTimerEnabled(draft, tick);
  const countdown = useDraftCountdown();
  const graceRemaining = countdown.graceRemainingMs;

  // Map team's reserve to the correct slot. Hook already accounted for
  // active-team consumption (only the active team's reserve burns down).
  const getTeamReserve = (team: typeof teamA): number => {
    const defaultReserve = team?.reserve_time_remaining ?? 90000;
    if (!team || !tick) return defaultReserve;
    if (tick.team_a_id === team.id) return countdown.teamAReserveMs;
    if (tick.team_b_id === team.id) return countdown.teamBReserveMs;
    return defaultReserve;
  };

  const teamAReserve = getTeamReserve(teamA);
  const teamBReserve = getTeamReserve(teamB);

  // Critical-reserve pulse fires only on the team whose reserve is
  // actually burning down — gating on the topbar's team identity (not the
  // tick's team_a/team_b ordering, which is by ID) avoids both teams
  // pulsing in unison when both happen to start a round under 30s, and
  // avoids a brief flash after `hero_selected` nulls active_team_id.
  const teamAIsCritical =
    timerEnabled &&
    graceRemaining === 0 &&
    teamAReserve < RESERVE_CRITICAL_MS &&
    tick?.active_team_id != null &&
    teamA?.id === tick.active_team_id;
  const teamBIsCritical =
    timerEnabled &&
    graceRemaining === 0 &&
    teamBReserve < RESERVE_CRITICAL_MS &&
    tick?.active_team_id != null &&
    teamB?.id === tick.active_team_id;

  // Get current action type from round data
  const currentAction = currentRound?.action_type ?? 'pick';

  // Memoize progress counts to avoid filtering on every tick update
  const teamAProgress = useMemo(() => {
    const completed = draft.rounds.filter(
      (r) => r.draft_team === teamA?.id && r.state === 'completed',
    ).length;
    const total = draft.rounds.filter((r) => r.draft_team === teamA?.id).length;
    return { completed, total };
  }, [draft.rounds, teamA?.id]);

  const teamBProgress = useMemo(() => {
    const completed = draft.rounds.filter(
      (r) => r.draft_team === teamB?.id && r.state === 'completed',
    ).length;
    const total = draft.rounds.filter((r) => r.draft_team === teamB?.id).length;
    return { completed, total };
  }, [draft.rounds, teamB?.id]);

  // Get non-captain members (filter out captain from members list)
  const teamAMembers = useMemo(() => {
    if (!teamA?.members) return [];
    return teamA.members
      .filter((m) => m.pk !== teamA.captain?.pk)
      .slice(0, memberDisplayLimit);
  }, [teamA?.members, teamA?.captain?.pk, memberDisplayLimit]);

  const teamBMembers = useMemo(() => {
    if (!teamB?.members) return [];
    return teamB.members
      .filter((m) => m.pk !== teamB.captain?.pk)
      .slice(0, memberDisplayLimit);
  }, [teamB?.members, teamB?.captain?.pk, memberDisplayLimit]);

  // Helper to render a player avatar with name underneath
  const renderPlayer = (
    player: NonNullable<DraftTeam['captain']>,
    isCaptain: boolean,
    testIdPrefix: string,
  ) => (
    <PlayerPopover key={`player-${player.pk}`} player={captainToUser(player)}>
      <button
        className="flex flex-col items-center hover:bg-white/10 rounded p-0.5 sm:p-1 min-w-[32px] sm:min-w-[48px]"
        data-testid={`${testIdPrefix}-button`}
      >
        <UserAvatar
          user={player}
          size="sm"
          border={isCaptain ? 'captain' : 'none'}
          className={cn(
            isCaptain
              ? 'w-6 h-6 sm:w-8 sm:h-8 md:w-10 md:h-10'
              : 'w-5 h-5 sm:w-6 sm:h-6 md:w-8 md:h-8 opacity-80 hover:opacity-100',
          )}
          data-testid={`${testIdPrefix}-avatar`}
        />
        <span
          className={cn(
            'text-[10px] sm:text-xs truncate max-w-[40px] sm:max-w-[56px] mt-0.5 sm:mt-1 hidden sm:block',
            isCaptain ? 'font-semibold text-captain' : 'text-muted-foreground',
          )}
          data-testid={`${testIdPrefix}-name`}
        >
          {DisplayName(player)}
        </span>
      </button>
    </PlayerPopover>
  );

  // Determine background color based on turn and action
  const getTopBarBackground = () => {
    if (!isMyTurn || draft.state !== 'drafting') {
      return 'bg-background';
    }
    return currentAction === 'ban' ? 'bg-ban-surface/90' : 'bg-pick-surface/90';
  };

  return (
    <div
      className={cn(
        getTopBarBackground(),
        brandBg,
        'border-b border-border shrink-0 transition-colors duration-300',
      )}
      data-testid="herodraft-topbar"
    >
      {/* Row 1: Teams - grid matches Row 2 so VS aligns over grace timer */}
      <div
        className="grid grid-cols-3 sm:grid-cols-5 items-center p-1 sm:p-2"
        data-testid="herodraft-teams-row"
      >
        {/* Team A: Captain on left, members flowing right */}
        <div
          className="flex items-center gap-0.5 sm:gap-1"
          data-testid="herodraft-team-a"
        >
          {/* Captain - hidden below md */}
          <div className="hidden md:block">
            {teamA?.captain &&
              renderPlayer(teamA.captain, true, 'herodraft-team-a-captain')}
          </div>
          {/* Team members - hidden on small screens */}
          <div className="hidden lg:flex items-center gap-0.5 sm:gap-1">
            {teamAMembers.map((member, idx) =>
              renderPlayer(member, false, `herodraft-team-a-member-${idx}`),
            )}
          </div>
        </div>

        {/* Progress A - hidden on mobile, visible sm+ */}
        <div className="hidden sm:block">
          {(draft.state === 'drafting' || draft.state === 'completed') && (
            <div
              className="text-center text-[10px] sm:text-xs text-muted-foreground"
              data-testid="herodraft-team-a-progress"
            >
              {teamAProgress.completed}/{teamAProgress.total}
            </div>
          )}
        </div>

        {/* Center: VS or YOUR TURN indicator */}
        <div
          className="text-center flex items-center justify-center gap-2"
          data-testid="herodraft-vs-section"
        >
          {/* Mobile-only progress counts inline with VS */}
          {(draft.state === 'drafting' || draft.state === 'completed') && (
            <span className="text-[10px] text-muted-foreground sm:hidden">
              {teamAProgress.completed}/{teamAProgress.total}
            </span>
          )}
          {isMyTurn && draft.state === 'drafting' ? (
            <div
              className="flex flex-col items-center animate-pulse-scale"
              data-testid="herodraft-your-turn-indicator"
            >
              <span
                className={cn(
                  'text-xs sm:text-sm font-bold tracking-wide',
                  currentAction === 'ban' ? 'text-ban' : 'text-pick',
                )}
              >
                YOUR TURN
              </span>
              <span
                className={cn(
                  'text-xl sm:text-3xl font-black tracking-wider',
                  currentAction === 'ban'
                    ? 'text-ban drop-shadow-[0_0_10px_color-mix(in_oklab,var(--color-ban)_50%,transparent)]'
                    : 'text-pick drop-shadow-[0_0_10px_color-mix(in_oklab,var(--color-pick)_50%,transparent)]',
                )}
              >
                {currentAction.toUpperCase()}
              </span>
            </div>
          ) : (
            <span className="text-lg sm:text-2xl font-bold text-muted-foreground">
              VS
            </span>
          )}
          {(draft.state === 'drafting' || draft.state === 'completed') && (
            <span className="text-[10px] text-muted-foreground sm:hidden">
              {teamBProgress.completed}/{teamBProgress.total}
            </span>
          )}
        </div>

        {/* Progress B - hidden on mobile, visible sm+ */}
        <div className="hidden sm:block">
          {(draft.state === 'drafting' || draft.state === 'completed') && (
            <div
              className="text-center text-[10px] sm:text-xs text-muted-foreground"
              data-testid="herodraft-team-b-progress"
            >
              {teamBProgress.completed}/{teamBProgress.total}
            </div>
          )}
        </div>

        {/* Team B: Members flowing left, Captain on right */}
        <div
          className="flex items-center justify-end gap-0.5 sm:gap-1"
          data-testid="herodraft-team-b"
        >
          {/* Team members (reversed order so they flow toward center) - hidden below lg */}
          <div className="hidden lg:flex items-center gap-0.5 sm:gap-1">
            {[...teamBMembers]
              .reverse()
              .map((member, idx) =>
                renderPlayer(member, false, `herodraft-team-b-member-${idx}`),
              )}
          </div>
          {/* Captain - hidden below md */}
          <div className="hidden md:block">
            {teamB?.captain &&
              renderPlayer(teamB.captain, true, 'herodraft-team-b-captain')}
          </div>
        </div>
      </div>

      {/* Row 2: Timers */}
      {timerEnabled ? (
        <div
          className="grid grid-cols-3 sm:grid-cols-5 items-center p-1 sm:p-2 border-t border-border"
          data-testid="herodraft-timers-row"
        >
          {/* Team A Reserve */}
          <div
            className={cn(
              'text-center font-mono text-sm sm:text-lg overflow-visible',
              teamAReserve < RESERVE_CRITICAL_MS && 'text-error',
            )}
            data-testid="herodraft-team-a-reserve"
          >
            <span className="text-[10px] sm:text-xs text-muted-foreground block">
              Reserve
            </span>
            <span
              className={cn(
                'inline-block origin-center',
                teamAIsCritical && 'animate-reserve-critical',
              )}
              data-testid="herodraft-team-a-reserve-time"
            >
              {formatTime(teamAReserve)}
            </span>
          </div>

          <div className="hidden sm:block" />

          {/* Current pick timer */}
          <div className="text-center" data-testid="herodraft-grace-timer">
            <span
              className="text-[10px] sm:text-xs text-muted-foreground block uppercase"
              data-testid="herodraft-current-action"
            >
              {currentAction}
            </span>
            <span
              className={cn(
                'font-mono text-xl sm:text-2xl font-bold inline-block origin-center',
                graceRemaining < GRACE_URGENT_MS
                  ? 'text-error animate-grace-urgent'
                  : 'text-turn',
              )}
              data-testid="herodraft-grace-time"
            >
              {formatTime(graceRemaining)}
            </span>
          </div>

          <div className="hidden sm:block" />

          {/* Team B Reserve */}
          <div
            className={cn(
              'text-center font-mono text-sm sm:text-lg overflow-visible',
              teamBReserve < RESERVE_CRITICAL_MS && 'text-error',
            )}
            data-testid="herodraft-team-b-reserve"
          >
            <span className="text-[10px] sm:text-xs text-muted-foreground block">
              Reserve
            </span>
            <span
              className={cn(
                'inline-block origin-center',
                teamBIsCritical && 'animate-reserve-critical',
              )}
              data-testid="herodraft-team-b-reserve-time"
            >
              {formatTime(teamBReserve)}
            </span>
          </div>
        </div>
      ) : (
        <div
          className="flex items-center justify-center gap-2 p-1 sm:p-2 border-t border-border"
          data-testid="herodraft-timers-row"
        >
          <span
            className="text-[10px] sm:text-xs text-muted-foreground uppercase"
            data-testid="herodraft-current-action"
          >
            {currentAction}
          </span>
          <span
            className="rounded-full border border-border bg-muted px-2 py-0.5 text-[10px] sm:text-xs text-muted-foreground"
            data-testid="herodraft-no-timer"
          >
            No turn timer
          </span>
        </div>
      )}
    </div>
  );
}
