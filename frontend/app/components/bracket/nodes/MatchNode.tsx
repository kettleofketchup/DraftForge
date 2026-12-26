import { type NodeProps, Position } from '@xyflow/react';
import { UsersRound } from 'lucide-react';
import { memo } from 'react';
import {
  LOBBY_DOT_BASE,
  lobbyStateDot,
  lobbyStateLabel,
  lobbyStateToneName,
  showLobbyDot,
} from '~/components/lobby/states';
import { Badge } from '~/components/ui/badge';
import { BaseHandle } from '~/components/ui/base-handle';
import {
  BaseNode,
  BaseNodeContent,
  BaseNodeHeader,
  BaseNodeHeaderTitle,
} from '~/components/ui/base-node';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import {
  bracketSideDisplay,
  displayWinner,
  lineupStatus,
  type SideDisplay,
  UNKNOWN_LINEUP_BADGE,
  UNKNOWN_LINEUP_HINT,
} from '~/features/game-lineups/selection';
import { cn } from '~/lib/utils';
import { BracketBadge } from '../BracketBadge';
import type { MatchNodeData } from '../types';
import { getRoundLabel } from '../utils/doubleElimination';

const statusConfig = {
  pending: { label: 'Upcoming', className: 'bg-muted text-muted-foreground' },
  live: { label: 'LIVE', className: 'bg-live text-on-media animate-pulse' },
  completed: { label: 'Final', className: 'bg-success/20 text-success' },
};

// Bracket type visual styling
const bracketTypeStyles = {
  winners: {
    bg: 'bg-background',
    border: 'border-node-edge/80',
    headerBg: '',
  },
  losers: {
    bg: 'bg-bracket-losers/20',
    border: 'border-node-edge/60',
    headerBg: 'bg-bracket-losers/30',
  },
  grand_finals: {
    bg: 'bg-bracket-grand-finals/10',
    border: 'border-node-edge/70',
    headerBg: 'bg-bracket-grand-finals/20',
  },
  swiss: {
    bg: 'bg-bracket-swiss/10',
    border: 'border-node-edge/70',
    headerBg: 'bg-bracket-swiss/20',
  },
};

export const MatchNode = memo(
  ({ data, selected }: NodeProps & { data: MatchNodeData }) => {
    const status = statusConfig[data.status];
    const roundLabel = getRoundLabel(data.bracketType, data.round);
    const bracketStyle =
      bracketTypeStyles[data.bracketType] || bracketTypeStyles.winners;

    const winnersBadgeLetter =
      data.bracketType === 'winners'
        ? data.badgeMapping?.winners[data.id]
        : undefined;
    const radiantBadgeLetter = data.badgeMapping?.losers[`${data.id}:radiant`];
    const direBadgeLetter = data.badgeMapping?.losers[`${data.id}:dire`];
    const winner = displayWinner(data);
    const lineupKey = lineupStatus(
      data.lineup,
      !!data.radiantTeam && !!data.direTeam,
    ).key;

    return (
      <BaseNode
        data-testid="bracket-match-node"
        data-bracket-type={data.bracketType}
        data-round={data.round}
        data-position={data.position}
        data-game-pk={data.gameId ?? ''}
        data-lineup-status={lineupKey}
        className={cn(
          'w-52 cursor-pointer transition-all relative',
          bracketStyle.bg,
          bracketStyle.border,
          selected && 'ring-2 ring-primary',
        )}
      >
        {/* Left handle - receives winner from previous match */}
        <BaseHandle type="target" position={Position.Left} />

        {/* Losers bracket badges - left side of slots */}
        {data.bracketType === 'losers' && radiantBadgeLetter && (
          <BracketBadge
            letter={radiantBadgeLetter}
            position="left"
            slot="top"
          />
        )}
        {data.bracketType === 'losers' && direBadgeLetter && (
          <BracketBadge
            letter={direBadgeLetter}
            position="left"
            slot="bottom"
          />
        )}

        {/* Header with round label and status */}
        <BaseNodeHeader className={cn('border-b pb-2', bracketStyle.headerBg)}>
          <BaseNodeHeaderTitle
            className="min-w-0 truncate text-xs text-muted-foreground"
            title={roundLabel}
          >
            {roundLabel}
          </BaseNodeHeaderTitle>
          <span className="flex shrink-0 items-center gap-1">
            {lineupKey === 'unknown' && (
              <Badge
                variant="outline"
                role="img"
                className="px-1 text-muted-foreground"
                title={`${UNKNOWN_LINEUP_BADGE}: ${UNKNOWN_LINEUP_HINT}`}
                aria-label={`${UNKNOWN_LINEUP_BADGE}: ${UNKNOWN_LINEUP_HINT}`}
                data-testid="match-current-teams"
              >
                <UsersRound aria-hidden="true" />
              </Badge>
            )}
            {showLobbyDot(data.lobbyState) && (
              <span
                role="img"
                className={cn(LOBBY_DOT_BASE, lobbyStateDot(data.lobbyState))}
                title={`Lobby: ${lobbyStateLabel(data.lobbyState)}`}
                aria-label={`Lobby: ${lobbyStateLabel(data.lobbyState)}`}
                data-testid="match-lobby-dot"
                data-lobby-state={data.lobbyState}
                data-lobby-tone={lobbyStateToneName(data.lobbyState)}
              />
            )}
            <Badge
              variant="outline"
              className={cn('text-xs', status.className)}
            >
              {status.label}
            </Badge>
          </span>
        </BaseNodeHeader>

        {/* Team slots */}
        <BaseNodeContent className="gap-1 p-2">
          <TeamSlot
            display={bracketSideDisplay(data, 'radiant')}
            score={data.radiantScore}
            isWinner={winner === 'radiant'}
            isCompleted={data.status === 'completed'}
            slot="radiant"
          />
          <div className="border-t my-1" />
          <TeamSlot
            display={bracketSideDisplay(data, 'dire')}
            score={data.direScore}
            isWinner={winner === 'dire'}
            isCompleted={data.status === 'completed'}
            slot="dire"
          />
        </BaseNodeContent>

        {/* Right handle - winner advances to next match */}
        <BaseHandle type="source" position={Position.Right} />

        {/* Winners bracket badge - right side */}
        {winnersBadgeLetter && (
          <BracketBadge letter={winnersBadgeLetter} position="right" />
        )}
      </BaseNode>
    );
  },
);

MatchNode.displayName = 'MatchNode';

interface TeamSlotProps {
  display: SideDisplay;
  score?: number;
  isWinner: boolean;
  isCompleted: boolean;
  slot: 'radiant' | 'dire';
}

function TeamSlot({
  display,
  score,
  isWinner,
  isCompleted,
  slot,
}: TeamSlotProps) {
  if (display.mode === 'empty') {
    return (
      <div
        className="flex items-center gap-2 p-1.5 rounded bg-muted/50"
        data-testid={`bracket-team-slot-${slot}`}
        data-team-status="empty"
      >
        <div className="h-6 w-6 rounded-full bg-muted" />
        <span className="text-xs text-muted-foreground italic">TBD</span>
      </div>
    );
  }

  // Captain's current name and avatar; a pinned side whose recorded captain
  // differs from today's falls back to the recorded team name.
  const pinned = display.mode === 'pinned';
  const captain = pinned ? display.captain : display.team.captain;
  const teamName = pinned ? display.side.name : display.team.name;
  const teamPk = pinned ? display.side.team_identity_id : display.team.pk;
  const displayName = captain ? DisplayName(captain) : teamName || 'Unknown';

  return (
    <div
      className={cn(
        'flex items-center gap-2 p-1.5 rounded transition-colors',
        isWinner && isCompleted && 'bg-success/10',
        !isWinner && isCompleted && 'opacity-50',
      )}
      data-testid={`bracket-team-slot-${slot}`}
      data-team-status={
        isCompleted ? (isWinner ? 'winner' : 'loser') : 'pending'
      }
      data-team-pk={teamPk}
      data-team-view={display.mode}
    >
      {/* Captain avatar */}
      <UserAvatar
        user={captain ?? undefined}
        fallbackName={teamName || 'Unknown'}
        size="sm"
      />

      {/* Captain username */}
      <span
        className={cn(
          'flex-1 text-sm truncate min-w-[60px] max-w-[120px]',
          isWinner && isCompleted && 'font-semibold',
        )}
        title={displayName}
      >
        {displayName}
      </span>

      {/* Score (if completed) */}
      {isCompleted && score !== undefined && (
        <span
          className={cn(
            'text-sm font-mono',
            isWinner ? 'text-success font-bold' : 'text-muted-foreground',
          )}
        >
          {score}
        </span>
      )}

      {/* Winner indicator */}
      {isWinner && isCompleted && (
        <span
          className="text-success"
          data-testid={`bracket-winner-check-${slot}`}
        >
          &#x2713;
        </span>
      )}
    </div>
  );
}
