import { memo, useMemo } from 'react';
import { PlayerPopover } from '~/components/player';
import { Badge } from '~/components/ui/badge';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { DisplayName } from '~/components/user/avatar';
import { RolePositions } from '~/components/user/positions';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import type { UserType } from './types';

/** Dota profile data from EventSignupSerializer.dota_profile */
export interface DotaProfileData {
  positions: {
    pos_1: boolean;
    pos_2: boolean;
    pos_3: boolean;
    pos_4: boolean;
    pos_5: boolean;
  };
  rank_status: string;
  rank_medal: string | null;
  mmr: number | null;
  rank_screenshot: string | null;
  battlecup_screenshot: string | null;
  battle_cup_tier: number | null;
}

interface UserEventStripProps {
  user: UserType;
  dotaProfile?: DotaProfileData | null;
  /** Self-reported rank for non-Dota games, e.g. Deadlock. */
  selfReportedRank?: string | null;

  /** Slot for status badge (signup status, position number) */
  contextSlot?: React.ReactNode;

  /** Slot for admin action buttons */
  actionSlot?: React.ReactNode;

  className?: string;
  'data-testid'?: string;
}

/**
 * Convert DotaProfile boolean positions to the UserType.positions format
 * that RolePositions expects (number = preference rank, 0 = not selected).
 */
export function dotaProfileToPositions(
  positions: DotaProfileData['positions'] | undefined,
): UserType['positions'] | null {
  if (!positions) return null;
  // Assign rank 1 to all selected positions (DotaProfile doesn't track preference order)
  return {
    carry: positions.pos_1 ? 1 : 0,
    mid: positions.pos_2 ? 1 : 0,
    offlane: positions.pos_3 ? 1 : 0,
    soft_support: positions.pos_4 ? 1 : 0,
    hard_support: positions.pos_5 ? 1 : 0,
  };
}

function battleCupTier(profile: DotaProfileData | null | undefined) {
  return !profile?.rank_medal && profile?.rank_status === 'never'
    ? profile.battle_cup_tier
    : null;
}

/** Text of `EventStripRankBadges`, for tooltips that stand in for them. */
export function eventStripRankLabels(
  dotaProfile: DotaProfileData | null | undefined,
  selfReportedRank?: string | null,
): string[] {
  const tier = battleCupTier(dotaProfile);
  return [
    selfReportedRank,
    dotaProfile?.rank_medal,
    tier ? `BC T${tier}` : null,
    dotaProfile?.mmr ? `MMR ${dotaProfile.mmr.toLocaleString()}` : null,
    dotaProfile?.rank_screenshot ? 'Screenshot verified' : null,
  ].filter((l): l is string => !!l);
}

/** Rank (medal, Battle Cup tier or self-reported), MMR and screenshot badges. */
export function EventStripRankBadges({
  dotaProfile,
  selfReportedRank,
}: {
  dotaProfile?: DotaProfileData | null;
  selfReportedRank?: string | null;
}) {
  const tier = battleCupTier(dotaProfile);
  return (
    <>
      {selfReportedRank && (
        <Badge
          data-testid="event-strip-self-reported-rank"
          variant="outline"
          className="shrink-0 px-1.5 py-0 text-xs font-medium text-rank-ranked border-rank-ranked/30"
        >
          {selfReportedRank}
        </Badge>
      )}
      {dotaProfile?.rank_medal && (
        <Badge
          variant="outline"
          className="shrink-0 px-1.5 py-0 text-xs font-medium text-rank-ranked border-rank-ranked/30"
        >
          {dotaProfile.rank_medal}
        </Badge>
      )}
      {tier ? (
        <Badge
          variant="outline"
          className="shrink-0 px-1.5 py-0 text-xs font-medium text-rank-unranked border-rank-unranked/30"
        >
          BC T{tier}
        </Badge>
      ) : null}
      {dotaProfile?.mmr ? (
        <Badge
          variant="secondary"
          className="shrink-0 px-1.5 py-0 text-xs font-mono text-foreground-strong"
        >
          {dotaProfile.mmr.toLocaleString()}
        </Badge>
      ) : null}
      {dotaProfile?.rank_screenshot && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge
              variant="outline"
              className="shrink-0 px-1 py-0 text-[10px] text-success border-success/30 cursor-help"
            >
              ✓ SS
            </Badge>
          </TooltipTrigger>
          <TooltipContent side="top" className="text-xs">
            Screenshot verified
          </TooltipContent>
        </Tooltip>
      )}
    </>
  );
}

/**
 * Event signup strip showing user info + Dota 2 profile data.
 * Used on the event page signups/waitlist tabs.
 *
 * Layout: [Avatar] [Name + Positions] [Medal/MMR] [Context] [Actions]
 */
export const UserEventStrip = memo(
  ({
    user,
    dotaProfile,
    selfReportedRank,
    contextSlot,
    actionSlot,
    className,
    'data-testid': testId,
  }: UserEventStripProps) => {
    const { fullName, displayedName } = useMemo(
      () => ({
        fullName: DisplayName(user),
        displayedName: DisplayName(user, 20),
      }),
      [user?.username, user?.nickname],
    );

    // Build a fake user object with positions for RolePositions component
    const userWithPositions = useMemo(() => {
      const positions = dotaProfileToPositions(dotaProfile?.positions);
      if (!positions) return null;
      return { ...user, positions } as UserType;
    }, [user, dotaProfile?.positions]);

    const rankDisplay =
      eventStripRankLabels(dotaProfile, selfReportedRank).length > 0 ? (
        <div className="flex items-center gap-1">
          <EventStripRankBadges
            dotaProfile={dotaProfile}
            selfReportedRank={selfReportedRank}
          />
        </div>
      ) : null;

    return (
      <div
        className={cn(
          'flex items-center gap-2 rounded-lg p-1.5 transition-colors',
          'border border-border/50 bg-muted/25 hover:bg-muted/45',
          className,
        )}
        data-testid={testId}
      >
        {/* Avatar */}
        <PlayerPopover player={user}>
          <UserAvatar
            user={user}
            size="md"
            className="cursor-pointer shrink-0"
          />
        </PlayerPopover>

        {/* Name + Positions */}
        <div className="min-w-0 flex flex-col justify-center">
          <PlayerPopover player={user}>
            <span
              className="text-sm font-medium cursor-pointer hover:text-primary hover:[text-decoration-line:var(--link-cue)] transition-colors leading-tight"
              title={fullName.length > 20 ? fullName : undefined}
            >
              {displayedName}
            </span>
          </PlayerPopover>
          {userWithPositions && (
            <div className="mt-0.5">
              <RolePositions
                user={userWithPositions}
                compact
                disableTooltips
                unranked
              />
            </div>
          )}
        </div>

        {/* Medal / MMR / Screenshot status */}
        {rankDisplay && (
          <div className="hidden sm:flex items-center gap-1 shrink-0">
            {rankDisplay}
          </div>
        )}

        {/* Context Slot (status badge, position number) */}
        {contextSlot && (
          <div className="flex-1 text-right text-xs">{contextSlot}</div>
        )}
        {!contextSlot && <div className="flex-1" />}

        {/* Action Slot (admin buttons) */}
        {actionSlot && <div className="shrink-0">{actionSlot}</div>}
      </div>
    );
  },
);

UserEventStrip.displayName = 'UserEventStrip';
