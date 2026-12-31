import { memo, useMemo } from 'react';
import {
  GAME_LABEL,
  GAME_SHORT_LABEL,
  GAME_TYPE,
  type GameTypeValue,
  showsLeagueMmr,
} from '~/components/game/constants';
import { PlayerPopover } from '~/components/player';
import { Badge } from '~/components/ui/badge';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useContextGameType } from '~/hooks/useGameType';
import { usePlayerPositions } from '~/hooks/usePlayerPositions';
import { cn } from '~/lib/utils';
import { selectOrgMmr } from '~/store/selectOrgMmr';
import { isUserEntry, type UserEntry } from '~/store/userCacheTypes';
import { RolePositions } from './positions';
import type { UserType } from './types';
import {
  type StatsBreakpoint,
  UserStripLeagueStats,
} from './UserStripLeagueStats';

export interface UserStripProps {
  user: UserType | UserEntry;

  /** Optional slot for contextual data (e.g., projected MMR, pick order) */
  contextSlot?: React.ReactNode;

  /** Optional slot for action button (e.g., Pick, Remove) */
  actionSlot?: React.ReactNode;

  /** Optional league ID for context-specific stats in mini profile */
  leagueId?: number;

  /** Optional organization ID for context-specific stats in mini profile */
  organizationId?: number;

  /**
   * Recorded rating for a pinned team state. When set (even to null) it
   * replaces the contextual org MMR and hides the league MMR badge.
   */
  pinnedRating?: number | null;

  /** Overrides the page's game (useContextGameType) for the org MMR badge. */
  gameType?: GameTypeValue;

  /** League pk for the ticket-match stats column; independent of the L: badge */
  statsLeagueId?: number | null;

  /** Container width at which the stats column appears; 'wide' for rows with heavy slots */
  statsBreakpoint?: StatsBreakpoint;

  /** Compact mode - reduced padding, smaller avatar */
  compact?: boolean;

  /** Show border around the strip (default true) */
  showBorder?: boolean;

  /** Show position badges (default true) */
  showPositions?: boolean;

  /**
   * Show MMR badges (default true). Set false in contexts where MMR is
   * irrelevant (e.g. Discord DM history, claim approval lists). When true,
   * each badge still auto-hides when 0/undefined, and the League badge also
   * hides when `showsLeagueMmr(gameType)` is false.
   */
  showMmr?: boolean;

  /**
   * Cap the displayed nickname/username at N characters. When set, overrides
   * the default mobile-15 / desktop-20 caps from `DisplayName` and also
   * relaxes the span's min-width so the strip can collapse into tighter
   * action columns (e.g. captain selection on iPhone-SE).
   */
  nameMaxLength?: number;

  /** Below sm, move the context and action slots to their own full-width row. */
  wrapOnMobile?: boolean;

  /** Additional CSS classes */
  className?: string;

  /** Test ID for the component */
  'data-testid'?: string;
}

// Dota keeps the legacy "B:" text that Playwright layout probes match on.
function orgMmrPrefix(gameType: GameTypeValue): string {
  return gameType === GAME_TYPE.DOTA2 ? 'B:' : `${GAME_SHORT_LABEL[gameType]}:`;
}

export const userStripPropsAreEqual = (
  prev: UserStripProps,
  next: UserStripProps,
): boolean => {
  // Entity adapter guarantees new reference = changed data
  if (prev.user !== next.user) return false;

  // Slots - referential equality (parent should memoize if needed)
  if (prev.contextSlot !== next.contextSlot) return false;
  if (prev.actionSlot !== next.actionSlot) return false;

  // Context IDs
  if (prev.leagueId !== next.leagueId) return false;
  if (prev.organizationId !== next.organizationId) return false;
  if (prev.pinnedRating !== next.pinnedRating) return false;
  if (prev.gameType !== next.gameType) return false;
  if (prev.statsLeagueId !== next.statsLeagueId) return false;
  if (prev.statsBreakpoint !== next.statsBreakpoint) return false;

  // Display options
  if (prev.compact !== next.compact) return false;
  if (prev.showBorder !== next.showBorder) return false;
  if (prev.showPositions !== next.showPositions) return false;
  if (prev.showMmr !== next.showMmr) return false;
  if (prev.nameMaxLength !== next.nameMaxLength) return false;
  if (prev.wrapOnMobile !== next.wrapOnMobile) return false;

  // Styling
  if (prev.className !== next.className) return false;

  return true;
};

export const UserStrip = memo(
  ({
    user,
    contextSlot,
    actionSlot,
    leagueId,
    organizationId,
    pinnedRating,
    gameType: gameTypeOverride,
    statsLeagueId,
    statsBreakpoint = 'default',
    compact = false,
    showBorder = true,
    showPositions = true,
    showMmr = true,
    nameMaxLength,
    wrapOnMobile = false,
    className,
    'data-testid': testId,
  }: UserStripProps) => {
    const gameType = useContextGameType(gameTypeOverride);
    // Memoize display names to avoid recalculating
    const { fullName, displayedName, displayedNameMobile } = useMemo(
      () => ({
        fullName: DisplayName(user),
        displayedName: DisplayName(user, nameMaxLength ?? 20),
        displayedNameMobile: DisplayName(user, nameMaxLength ?? 15),
      }),
      [user?.username, user?.nickname, nameMaxLength],
    );

    // Memoize MMR values to prevent badge re-renders
    const pinned = pinnedRating !== undefined;
    const orgMmr = pinned
      ? pinnedRating
      : isUserEntry(user)
        ? selectOrgMmr(user, organizationId, gameType)
        : user.mmr;
    const baseMmr = useMemo(
      () => (orgMmr ?? 0).toLocaleString().padStart(6, '\u2007'),
      [orgMmr],
    );

    const leagueMmrValue =
      pinned || !showsLeagueMmr(gameType)
        ? undefined
        : isUserEntry(user)
          ? leagueId
            ? user.leagueData[leagueId]?.mmr
            : undefined
          : (user as UserType & { league_mmr?: number }).league_mmr;
    const leagueMmr = useMemo(
      () => (leagueMmrValue ?? 0).toLocaleString().padStart(6, '\u2007'),
      [leagueMmrValue],
    );

    // Memoize the entire MMR badge sections to prevent Tooltip/Radix re-renders
    const baseMmrBadge = useMemo(
      () => (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge
              variant="outline"
              className="px-1.5 py-0 text-xs font-mono cursor-help text-foreground-strong"
              data-testid="user-strip-org-mmr"
            >
              <span>{orgMmrPrefix(gameType)}</span>
              <span className="ml-0.5 inline-block min-w-[6ch] text-right">
                {baseMmr}
              </span>
            </Badge>
          </TooltipTrigger>
          <TooltipContent
            side="top"
            className="text-xs bg-popover text-popover-foreground"
          >
            <p className="font-semibold text-foreground">
              {pinned ? 'Recorded ' : ''}
              {GAME_LABEL[gameType]} org MMR
            </p>
          </TooltipContent>
        </Tooltip>
      ),
      [baseMmr, gameType, pinned],
    );

    const leagueMmrBadge = useMemo(
      () => (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge
              variant="secondary"
              className="px-1.5 py-0 text-xs font-mono cursor-help bg-primary/20 text-foreground-strong"
            >
              <span>L:</span>
              <span className="ml-0.5 inline-block min-w-[6ch] text-right">
                {leagueMmr}
              </span>
            </Badge>
          </TooltipTrigger>
          <TooltipContent
            side="top"
            className="text-xs bg-popover text-popover-foreground"
          >
            <p className="font-semibold text-foreground">League MMR</p>
            <p className="text-muted-foreground">Performance-adjusted rating</p>
          </TooltipContent>
        </Tooltip>
      ),
      [leagueMmr],
    );

    // Reactive gameType-aware positions over the list-populated entity adapter
    // (fall back to the passed user.positions off-Dota / pre-cache). RolePositions
    // re-resolves internally too; subscribing here keeps the memo dep reactive.
    const playerPositions =
      usePlayerPositions(user?.pk ?? -1) ?? user?.positions;
    const showStats = statsLeagueId != null;

    // Memoize positions to prevent re-renders
    const positions = useMemo(
      () => <RolePositions user={user} compact disableTooltips fillEmpty />,
      [user, playerPositions],
    );

    const trailing = (
      <>
        {/* Column 4: Context Slot (flex-1 to push action to end) */}
        {contextSlot && (
          <div className="flex-1 text-right text-xs">{contextSlot}</div>
        )}

        {/* Spacer when no context slot */}
        {!contextSlot && <div className="flex-1" />}

        {/* Column 5: Action Slot */}
        {actionSlot && <div className="shrink-0">{actionSlot}</div>}
      </>
    );

    return (
      <div
        className={cn(
          'flex items-center gap-2 rounded-lg transition-colors',
          wrapOnMobile && 'flex-wrap sm:flex-nowrap',
          compact ? 'p-1' : 'p-2',
          showBorder && 'border border-border/50',
          'bg-muted/25 hover:bg-muted/45',
          showStats && '@container',
          className,
        )}
        data-testid={testId}
      >
        {/* Column 1: Avatar */}
        <PlayerPopover player={user} statsLeagueId={statsLeagueId}>
          <UserAvatar
            user={user}
            size={compact ? 'md' : 'lg'}
            className="cursor-pointer shrink-0"
          />
        </PlayerPopover>

        {/* Column 2: Name + Positions (grouped) */}
        <div className="min-w-0 flex flex-col justify-center">
          {/* Row 1: Name */}
          <PlayerPopover player={user} statsLeagueId={statsLeagueId}>
            <span
              className={cn(
                'text-sm font-medium cursor-pointer hover:text-primary hover:[text-decoration-line:var(--link-cue)] transition-colors leading-tight inline-block truncate',
                // Fixed width when capped so MMR column lines up across rows.
                nameMaxLength == null
                  ? showStats
                    ? 'min-w-[12ch]'
                    : 'min-w-[15ch] sm:min-w-[20ch]'
                  : 'w-[var(--name-width)]',
              )}
              style={
                nameMaxLength == null
                  ? undefined
                  : ({
                      '--name-width': `${nameMaxLength}ch`,
                    } as React.CSSProperties)
              }
              title={fullName.length > 12 ? fullName : undefined}
            >
              <span className="hidden sm:inline">{displayedName}</span>
              <span className="sm:hidden">{displayedNameMobile}</span>
            </span>
          </PlayerPopover>
          {/* Row 2: Positions - fillEmpty ensures consistent width */}
          {showPositions && <div className="mt-0.5">{positions}</div>}
        </div>

        {/* Column 3: MMR (stacked vertically - org on top, League below) */}
        {showMmr && (orgMmr || leagueMmrValue) ? (
          <div className="flex flex-col justify-center gap-0.5 shrink-0">
            {orgMmr ? baseMmrBadge : null}
            {leagueMmrValue ? leagueMmrBadge : null}
          </div>
        ) : null}

        {statsLeagueId != null && user.pk != null ? (
          <UserStripLeagueStats
            leaguePk={statsLeagueId}
            player={user}
            breakpoint={statsBreakpoint}
          />
        ) : null}

        {wrapOnMobile ? (
          <div className="flex basis-full items-center gap-2 sm:contents">
            {trailing}
          </div>
        ) : (
          trailing
        )}
      </div>
    );
  },
  userStripPropsAreEqual,
);

UserStrip.displayName = 'UserStrip';
