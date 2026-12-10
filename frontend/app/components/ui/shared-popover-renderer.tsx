import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { GAME_SHORT_LABEL, toGameType } from '~/components/game/constants';
import { PlayerLeagueSummary } from '~/components/player/PlayerLeagueSummary';
import { PlayerModal } from '~/components/player/PlayerModal';
import { TeamModal } from '~/components/team/TeamModal';
import {
  PinnedTeamPopoverContent,
  TeamPopoverContent,
} from '~/components/team/TeamPopoverContent';
import { RolePositions } from '~/components/user/positions';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useGameType } from '~/hooks/useGameType';
import { useLeagueStore } from '~/store/leagueStore';
import { useOrgStore } from '~/store/orgStore';
import { useUserStore } from '~/store/userStore';
import { useSharedPopover } from './shared-popover-context';
import {
  type HoverCardPlacement,
  placeHoverCard,
} from './shared-popover-placement';

const PLAYER_CARD_WIDTH = 400;
const TEAM_CARD_WIDTH = 640;

const PlayerPopoverContent: React.FC<{
  player: UserType;
  statsLeagueId?: number | null;
}> = ({ player, statsLeagueId }) => {
  const gameType = useGameType();
  const playerName = player.nickname || player.username || 'Unknown';
  const mmrGame = gameType ?? toGameType(player.mmr_game_type);

  return (
    <div className="flex flex-col gap-3 w-full overflow-hidden">
      {/* Header: Avatar + Name/MMR */}
      <div className="flex items-center gap-4 min-w-0">
        <UserAvatar user={player} size="xl" className="shrink-0" />
        <div className="min-w-0 flex-1 overflow-hidden">
          <p className="font-semibold text-foreground text-lg truncate">
            {playerName}
          </p>
          {player.mmr && (
            <p
              className="text-sm text-foreground/70"
              data-testid="player-popover-mmr"
            >
              {GAME_SHORT_LABEL[mmrGame]} {player.mmr.toLocaleString()}
            </p>
          )}
        </div>
      </div>
      {/* Positions - pt-1 pl-1 accommodates absolute positioned rank badges */}
      <div className="w-full pt-1 pl-1">
        <div className="flex flex-wrap gap-1">
          <RolePositions user={player} disableTooltips />
        </div>
      </div>
      {statsLeagueId != null && player.pk != null && (
        <PlayerLeagueSummary
          leaguePk={statsLeagueId}
          userId={player.pk}
          compact
        />
      )}
      <p className="text-xs text-foreground/60 text-center">
        Click for full profile
      </p>
    </div>
  );
};

export const SharedPopoverRenderer: React.FC = () => {
  const {
    state,
    scheduleHidePopover,
    cancelHidePopover,
    showPlayerPopover,
    openPlayerModal,
    openTeamModal,
    playerModalState,
    teamModalState,
    setPlayerModalOpen,
    setTeamModalOpen,
  } = useSharedPopover();

  const currentOrg = useOrgStore((s) => s.currentOrg);
  const currentLeague = useLeagueStore((s) => s.currentLeague);
  const modalTarget = teamModalState.team;
  const snapshotTeam = modalTarget?.mode === 'live' ? modalTarget.team : null;
  const liveTeam = useUserStore((s) =>
    snapshotTeam?.pk != null
      ? s.tournament?.teams?.find((t) => t.pk === snapshotTeam.pk)
      : undefined,
  );
  const teamModalTeam = liveTeam ?? snapshotTeam;

  const popoverRef = useRef<HTMLDivElement>(null);
  const [placement, setPlacement] = useState<HoverCardPlacement>({
    top: 0,
    left: 0,
    width: PLAYER_CARD_WIDTH,
  });
  const isHoveringPopoverRef = useRef(false);

  // Place the card from its measured size; re-place when it or the viewport resizes.
  const placePopover = useCallback(() => {
    if (state.anchorEl && state.isOpen) {
      const isTeam = state.type === 'team';
      const next = placeHoverCard(
        state.anchorEl.getBoundingClientRect(),
        isTeam ? TEAM_CARD_WIDTH : PLAYER_CARD_WIDTH,
        popoverRef.current?.offsetHeight || (isTeam ? 400 : 280),
        {
          width: document.documentElement.clientWidth,
          height: window.innerHeight,
        },
      );
      setPlacement((prev) =>
        prev.top === next.top &&
        prev.left === next.left &&
        prev.width === next.width
          ? prev
          : next,
      );
    }
  }, [state.anchorEl, state.isOpen, state.type]);

  useLayoutEffect(placePopover, [placePopover]);

  useEffect(() => {
    const el = popoverRef.current;
    if (!state.isOpen || !el) return;
    window.addEventListener('resize', placePopover);
    const observer =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(placePopover);
    observer?.observe(el);
    return () => {
      window.removeEventListener('resize', placePopover);
      observer?.disconnect();
    };
  }, [state.isOpen, placePopover]);

  const handlePopoverMouseEnter = useCallback(() => {
    isHoveringPopoverRef.current = true;
    cancelHidePopover();
  }, [cancelHidePopover]);

  const handlePopoverMouseLeave = useCallback(() => {
    isHoveringPopoverRef.current = false;
    scheduleHidePopover();
  }, [scheduleHidePopover]);

  const handleClick = useCallback(() => {
    if (state.type === 'player' && state.player) {
      openPlayerModal(state.player, {
        organizationId: currentOrg?.pk,
        leagueId: currentLeague?.pk,
        statsLeagueId: state.context?.statsLeagueId,
      });
    } else if (state.type === 'team' && state.team) {
      openTeamModal(state.team.mode === 'live' ? state.team.team : state.team);
    }
  }, [
    state,
    openPlayerModal,
    openTeamModal,
    currentOrg?.pk,
    currentLeague?.pk,
  ]);

  const modals = (
    <>
      {playerModalState.player && (
        <PlayerModal
          player={playerModalState.player}
          open={playerModalState.open}
          onOpenChange={setPlayerModalOpen}
          leagueId={playerModalState.context?.leagueId}
          organizationId={playerModalState.context?.organizationId}
        />
      )}
      {modalTarget?.mode === 'pinned' ? (
        <TeamModal
          key={modalTarget.stateId}
          reference={modalTarget}
          open={teamModalState.open}
          onOpenChange={setTeamModalOpen}
          onViewCurrent={openTeamModal}
        />
      ) : (
        teamModalTeam && (
          <TeamModal
            team={teamModalTeam}
            open={teamModalState.open}
            onOpenChange={setTeamModalOpen}
          />
        )
      )}
    </>
  );

  const popoverContent = (
    <div
      ref={popoverRef}
      className={`fixed z-50 rounded-md border bg-popover text-popover-foreground shadow-md animate-in fade-in-0 zoom-in-95 ${
        state.type === 'team' ? 'p-0' : 'p-4'
      }`}
      style={{
        top: placement.top,
        left: placement.left,
        width: placement.width,
      }}
      onClick={handleClick}
      onMouseEnter={handlePopoverMouseEnter}
      onMouseLeave={handlePopoverMouseLeave}
      role="tooltip"
    >
      {state.type === 'player' && state.player && (
        <PlayerPopoverContent
          player={state.player}
          statsLeagueId={state.context?.statsLeagueId}
        />
      )}
      {state.type === 'team' && state.team?.mode === 'live' && (
        <TeamPopoverContent
          team={state.team.team}
          onPlayerHover={showPlayerPopover}
          onPlayerLeave={scheduleHidePopover}
          onPlayerClick={openPlayerModal}
        />
      )}
      {state.type === 'team' && state.team?.mode === 'pinned' && (
        <PinnedTeamPopoverContent reference={state.team} />
      )}
    </div>
  );

  // Modals keep one tree position so opening a popover never remounts them.
  return (
    <>
      {modals}
      {state.isOpen && createPortal(popoverContent, document.body)}
    </>
  );
};
