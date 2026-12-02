import React, { useCallback, useMemo, useRef } from 'react';
import type { TeamType } from '~/components/tournament/types';
import { useSharedPopoverActions } from '~/components/ui/shared-popover-context';
import { DisplayName } from '~/components/user/avatar';
import type { PinnedTeamReference } from '~/features/team-states/schemas';
import { pinnedTeamName, toDisplayTeam } from '~/features/team-states/view';

type TeamPopoverTriggerProps = {
  children: React.ReactNode;
} & (
  | { team: TeamType; reference?: undefined }
  | { reference: PinnedTeamReference; team?: undefined }
);

export const TeamPopoverTrigger: React.FC<TeamPopoverTriggerProps> = ({
  team: liveTeam,
  reference,
  children,
}) => {
  const { showTeamPopover, hidePopover, scheduleHidePopover, openTeamModal } =
    useSharedPopoverActions();
  const triggerRef = useRef<HTMLSpanElement>(null);
  const team: TeamType | PinnedTeamReference = reference ?? liveTeam;
  const label = useMemo(() => {
    if (reference) {
      return `View ${pinnedTeamName(toDisplayTeam(reference.state))} recorded roster`;
    }
    const captain = liveTeam.captain;
    const name =
      liveTeam.name || `${captain ? DisplayName(captain) : 'Unknown'}'s Team`;
    return `View ${name} roster`;
  }, [reference, liveTeam]);

  const handleMouseEnter = useCallback(() => {
    if (triggerRef.current) {
      showTeamPopover(team, triggerRef.current);
    }
  }, [team, showTeamPopover]);

  const handleMouseLeave = useCallback(() => {
    scheduleHidePopover();
  }, [scheduleHidePopover]);

  const handleClick = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      e.stopPropagation();
      openTeamModal(team);
    },
    [team, openTeamModal],
  );

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openTeamModal(team);
      } else if (e.key === 'Escape') {
        hidePopover();
      }
    },
    [team, openTeamModal, hidePopover],
  );

  return (
    <span
      ref={triggerRef}
      className="cursor-pointer h-full"
      role="button"
      tabIndex={0}
      aria-label={label}
      data-testid="team-popover-trigger"
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
    >
      {children}
    </span>
  );
};
