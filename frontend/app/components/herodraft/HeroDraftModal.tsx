// frontend/app/components/herodraft/HeroDraftModal.tsx
import { ArrowLeft, Pause, Play, Users } from 'lucide-react';
import {
  useCallback,
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useNavigate } from 'react-router';
import { toast } from 'sonner';
import { LoginButton } from '~/components/navbar/login';
import { Button } from '~/components/ui/button';
import {
  HistoryButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '~/components/ui/dialog';
import { ConfirmDialog } from '~/components/ui/dialogs';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { VisuallyHidden } from '~/components/ui/visually-hidden';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useCanManageTournament } from '~/hooks/useCanManageTournament';
import { useDialogOpener } from '~/hooks/useDialogOpener';
import { cn } from '~/lib/utils';
import { useActivityViewStore } from '~/store/activityViewStore';
import { heroDraftSelectors, useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import {
  pauseDraft,
  resumeDraft,
  setReady,
  submitChoice,
  submitPick,
  triggerRoll,
} from './api';
import { HeroDraftChat } from './chat/HeroDraftChat';
import { CompletedDraftView } from './CompletedDraftView';
import { DraftPanel } from './DraftPanel';
import { CaptainToast, HeroActionToast } from './DraftToasts';
import { DraftTopBar } from './DraftTopBar';
import { HeroDraftHistoryModal } from './HeroDraftHistoryModal';
import { HeroGrid } from './HeroGrid';
import {
  DOTA_PRESENTATION,
  HeroDraftPresentationProvider,
  useHeroDraftPresentation,
  type HeroDraftPresentation,
} from './presentation';
import type { HeroDraft } from './types';

/** Shows which captain is currently choosing, with their avatar */
function WaitingForCaptain({
  rollWinnerTeam,
  teams,
  testId,
}: {
  rollWinnerTeam: HeroDraft['roll_winner'] | null;
  teams: HeroDraft['draft_teams'];
  testId: string;
}) {
  const winnerStillChoosing =
    rollWinnerTeam?.is_first_pick === null &&
    rollWinnerTeam?.is_radiant === null;
  const loserTeam = teams.find((t) => t.id !== rollWinnerTeam?.id);
  const choosingCaptain = winnerStillChoosing
    ? rollWinnerTeam?.captain
    : loserTeam?.captain;
  return (
    <div className="flex items-center gap-2" data-testid={testId}>
      {choosingCaptain && <UserAvatar user={choosingCaptain} size="md" />}
      <p>
        Waiting for{' '}
        <strong>
          {choosingCaptain ? DisplayName(choosingCaptain) : 'captain'}
        </strong>{' '}
        to choose...
      </p>
    </div>
  );
}

export function KickedOverlay({
  embedded,
  onClose,
}: {
  embedded: boolean;
  onClose: () => void;
}) {
  if (embedded) {
    return (
      <div
        className="absolute inset-0 z-50 flex items-center justify-center bg-black/80"
        data-testid="herodraft-kicked-overlay"
      >
        <div className="flex max-w-md flex-col items-center gap-4 px-6 text-center">
          <h2
            className="text-2xl font-bold text-warning"
            data-testid="herodraft-kicked-title"
          >
            This draft was opened in another window
          </h2>
          <PrimaryButton
            onClick={() =>
              useActivityViewStore.getState().remount('kicked_recover')
            }
            data-testid="herodraft-kicked-recover-btn"
          >
            Take control back
          </PrimaryButton>
        </div>
      </div>
    );
  }
  return (
    <div
      className="absolute inset-0 bg-black/80 flex items-center justify-center z-50"
      data-testid="herodraft-kicked-overlay"
    >
      <div className="text-center space-y-4 max-w-md px-6">
        <h2
          className="text-2xl font-bold text-warning"
          data-testid="herodraft-kicked-title"
        >
          Session Replaced
        </h2>
        <p
          className="text-text-secondary"
          data-testid="herodraft-kicked-message"
        >
          Another browser tab has taken over this draft session. Refresh this
          page to take control back.
        </p>
        <div className="flex flex-col gap-2 items-center pt-2">
          <Button
            variant="default"
            onClick={() => window.location.reload()}
            className="bg-warning hover:bg-warning/90 text-warning-foreground"
            data-testid="herodraft-kicked-refresh-btn"
          >
            Refresh Page
          </Button>
          <PrimaryButton
            size="sm"
            onClick={onClose}
            data-testid="herodraft-kicked-close-btn"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            Back to Bracket
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}

interface HeroDraftModalProps {
  draftId: number;
  open: boolean;
  onClose: () => void;
  /** Inside a Discord Activity there is no website to return to. */
  embedded?: boolean;
  activityHeader?: ReactNode;
  presentation?: HeroDraftPresentation;
}

export function HeroDraftModal({
  presentation = DOTA_PRESENTATION,
  ...props
}: HeroDraftModalProps) {
  return (
    <HeroDraftPresentationProvider value={presentation}>
      <HeroDraftModalContent {...props} />
    </HeroDraftPresentationProvider>
  );
}

function HeroDraftModalContent({
  draftId,
  open,
  onClose,
  embedded = false,
  activityHeader,
}: HeroDraftModalProps) {
  const { catalog, sides } = useHeroDraftPresentation();
  const navigate = useNavigate();
  const { currentUser, currentUserStatus } = useUserStore();
  const showActivityHeader = embedded && activityHeader != null;

  const draft = useHeroDraftStore((state) => state.draft);
  const canManage = useCanManageTournament(draft);
  const tick = useHeroDraftStore((state) => state.tick);
  const lastEvent = useHeroDraftStore((state) => state.lastEvent);
  const setSelectedHeroId = useHeroDraftStore(
    (state) => state.setSelectedHeroId,
  );
  const wsConnect = useHeroDraftStore((state) => state.connect);
  const wsReset = useHeroDraftStore((state) => state.reset);
  const wsReconnect = useHeroDraftStore((state) => state.reconnect);
  const chatViewerRole = useHeroDraftStore((state) => state.chat.viewer?.role);
  const startHeartbeat = useHeroDraftStore((state) => state.startHeartbeat);
  const isConnected = useHeroDraftStore(heroDraftSelectors.isConnected);
  const connectionError = useHeroDraftStore((state) => state.error);
  const wasKicked = useHeroDraftStore((state) => state.wasKicked);

  const [confirmHeroId, setConfirmHeroId] = useState<number | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showHistoryModal, setShowHistoryModal] = useState(false);
  const [resumeCountdown, setResumeCountdown] = useState<number | null>(null);
  const [pendingChoice, setPendingChoice] = useState<{
    type: 'pick_order' | 'side';
    value: 'first' | 'second' | 'radiant' | 'dire';
  } | null>(null);
  const [showFullDraft, setShowFullDraft] = useState(false);
  const historyOpener = useDialogOpener(showHistoryModal);
  const choiceOpener = useDialogOpener(pendingChoice !== null);

  const [returnTarget, setReturnTarget] = useState<{
    draftId: number;
    path: string | null;
  } | null>(null);
  const acceptedReturnPath =
    draft?.id === draftId && draft.tournament_id && draft.game
      ? `/tournament/${draft.tournament_id}/bracket/match/${draft.game}`
      : null;
  if (
    draft?.id === draftId &&
    (returnTarget?.draftId !== draftId ||
      returnTarget.path !== acceptedReturnPath)
  ) {
    setReturnTarget({ draftId, path: acceptedReturnPath });
  }
  const returnPath =
    returnTarget?.draftId === draftId ? returnTarget.path : null;

  const handleClose = useCallback(() => {
    // Leaving /activity drops the Activity credential and strands the iframe
    // on website routes that need cookie login.
    if (embedded) return;
    if (returnPath) {
      navigate(returnPath);
    } else {
      onClose();
    }
  }, [embedded, returnPath, navigate, onClose]);

  useEffect(() => {
    if (!open || !draftId) return;

    wsConnect(draftId);

    return () => {
      wsReset();
    };
  }, [open, draftId, wsConnect, wsReset]);

  // The socket identity is fixed at the handshake; a login or logout without a
  // reload must reconnect so the server resolves the new chat viewer. The
  // store's first resolve is not a login: the cookie already authenticated the
  // socket, and a needless reconnect would pause the draft for a captain.
  const currentUserKey = currentUser?.pk || null;
  const userBaselineRef = useRef<{ key: number | null } | null>(
    currentUserStatus === 'resolved' || currentUserKey !== null
      ? { key: currentUserKey }
      : null,
  );
  useEffect(() => {
    const baseline = userBaselineRef.current;
    if (baseline === null) {
      if (currentUserStatus === 'resolved') {
        userBaselineRef.current = { key: currentUserKey };
      }
      return;
    }
    if (baseline.key === currentUserKey) return;
    baseline.key = currentUserKey;
    if (!open || !draftId) return;
    wsReset();
    wsConnect(draftId);
  }, [currentUserKey, currentUserStatus, open, draftId, wsConnect, wsReset]);

  const getToastHero = useEffectEvent((heroId: number) =>
    catalog.getHero(heroId),
  );

  useEffect(() => {
    if (!lastEvent) return;

    console.log(
      '[HeroDraftModal] handleEvent:',
      lastEvent.event_type,
      lastEvent,
    );

    const draftTeam = lastEvent.draft_team;
    const captain = draftTeam?.captain;

    switch (lastEvent.event_type) {
      case 'captain_ready':
        toast(
          <CaptainToast
            captain={captain}
            message="is ready"
            messageClassName="text-info font-semibold"
          />,
        );
        break;
      case 'captain_connected': {
        // Server tags `is_reconnect: true` on subsequent connects (it knows
        // because it's the source of truth on draft_team.is_connected and the
        // HeroDraftEvent history). First connect for a captain in this draft
        // shows "joined"; later connects show "reconnected".
        const isReconnect =
          (lastEvent.metadata as { is_reconnect?: boolean })?.is_reconnect ===
          true;
        toast(
          <CaptainToast
            captain={captain}
            message={isReconnect ? 'reconnected' : 'joined'}
            messageClassName="text-success font-semibold"
          />,
        );
        break;
      }
      case 'captain_disconnected':
        toast(
          <CaptainToast
            captain={captain}
            message="disconnected"
            messageClassName="text-error font-semibold"
          />,
        );
        break;
      case 'draft_paused':
        toast.warning('Draft paused - waiting for captain to reconnect');
        setResumeCountdown(null);
        break;
      case 'resume_countdown': {
        const countdownSeconds =
          (lastEvent.metadata as { countdown_seconds?: number })
            ?.countdown_seconds ?? 3;
        setResumeCountdown(countdownSeconds);
        toast.info(`Resuming in ${countdownSeconds}...`);
        break;
      }
      case 'draft_resumed':
        toast.success('Draft resumed - all captains connected');
        setResumeCountdown(null);
        break;
      case 'roll_result':
        toast(
          <CaptainToast
            captain={captain}
            message="won the coin flip!"
            messageClassName="text-medal-gold font-semibold"
          />,
        );
        break;
      case 'hero_selected': {
        const heroId = lastEvent.metadata?.hero_id;
        const actionType = lastEvent.metadata?.action_type;
        const hero = heroId ? getToastHero(heroId) : undefined;
        const heroName = hero?.name ?? 'Unknown Hero';
        const heroIconUrl = heroId
          ? (hero?.iconUrl ?? '/placeholder-hero.png')
          : undefined;
        const action = actionType === 'ban' ? 'banned' : 'picked';

        toast(
          <HeroActionToast
            captain={captain}
            action={action}
            heroName={heroName}
            heroIconUrl={heroIconUrl}
          />,
        );
        break;
      }
      case 'draft_completed':
        toast.success('Draft completed!');
        break;
    }
  }, [lastEvent]);

  useEffect(() => {
    if (resumeCountdown === null || resumeCountdown <= 0) return;

    const timer = setTimeout(() => {
      setResumeCountdown((prev) =>
        prev !== null && prev > 0 ? prev - 1 : null,
      );
    }, 1000);

    return () => clearTimeout(timer);
  }, [resumeCountdown]);

  // Note: isCaptain check requires draft to be loaded, so we check both
  const isCaptainForHeartbeat = draft?.draft_teams.some(
    (t) => t.captain?.pk === currentUser?.pk,
  );
  useEffect(() => {
    if (isConnected && isCaptainForHeartbeat) {
      startHeartbeat();
    }
  }, [isConnected, isCaptainForHeartbeat, startHeartbeat]);

  // Auto-dismiss confirm dialog when round changes (fixes #72)
  // Handles: timer expiry (random pick), opponent completing turn, any round transition
  useEffect(() => {
    setConfirmHeroId(null);
    setSelectedHeroId(null);
  }, [draft?.current_round, setSelectedHeroId]);

  useEffect(() => {
    if (wasKicked) {
      toast.error('Connection replaced - you opened this draft in another tab');
    }
  }, [wasKicked]);

  // Alias for backwards compatibility
  const reconnect = wsReconnect;

  const handleHeroClick = useCallback(
    (heroId: number) => {
      if (!draft || !currentUser?.pk) {
        return;
      }

      const myTeam = draft.draft_teams.find(
        (t) => t.captain?.pk === currentUser.pk,
      );
      if (!myTeam) {
        return;
      }

      const currentRound =
        draft.current_round !== null ? draft.rounds[draft.current_round] : null;

      if (!currentRound || currentRound.draft_team !== myTeam.id) {
        toast.error("It's not your turn");
        return;
      }

      setConfirmHeroId(heroId);
    },
    [draft, currentUser],
  );

  const handleConfirmPick = async () => {
    console.log('[HeroDraftModal] handleConfirmPick:', {
      confirmHeroId,
      draft_id: draft?.id,
      draft_state: draft?.state,
      draft_current_round: draft?.current_round,
      isSubmitting,
    });

    if (!confirmHeroId || !draft || isSubmitting) {
      console.log('[HeroDraftModal] handleConfirmPick - early return:', {
        no_confirmHeroId: !confirmHeroId,
        no_draft: !draft,
        isSubmitting,
      });
      return;
    }

    setIsSubmitting(true);
    console.log('[HeroDraftModal] handleConfirmPick - calling submitPick...');
    try {
      // Don't call setDraft - WebSocket broadcasts state to all clients
      await submitPick(draft.id, confirmHeroId);
      console.log(
        '[HeroDraftModal] handleConfirmPick - submitPick completed successfully',
      );
      setConfirmHeroId(null);
      setSelectedHeroId(null);
    } catch (error: unknown) {
      console.error(
        '[HeroDraftModal] handleConfirmPick - submitPick failed:',
        error,
      );
      const axiosError = error as { response?: { data?: { error?: string } } };
      toast.error(axiosError.response?.data?.error || 'Failed to submit pick');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleReady = async () => {
    if (!draft || isSubmitting) return;
    setIsSubmitting(true);
    try {
      // Don't call setDraft here - WebSocket will broadcast the updated state
      // to all clients. Calling setDraft with API response can cause race conditions
      // where stale API data overwrites fresher WebSocket data.
      await setReady(draft.id);
      toast.success('You are ready!');
    } catch (error: unknown) {
      const axiosError = error as {
        response?: { status?: number; data?: { error?: string } };
      };
      if (
        axiosError.response?.status === 401 ||
        axiosError.response?.status === 403
      ) {
        toast.error('You are not logged in. Please refresh and log in again.');
      } else {
        toast.error(axiosError.response?.data?.error || 'Failed to set ready');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleTriggerRoll = async () => {
    if (!draft || isSubmitting) return;
    setIsSubmitting(true);
    try {
      // Don't call setDraft - WebSocket broadcasts state to all clients
      await triggerRoll(draft.id);
    } catch (error: unknown) {
      const axiosError = error as { response?: { data?: { error?: string } } };
      toast.error(axiosError.response?.data?.error || 'Failed to trigger roll');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handlePause = async () => {
    if (!draft || isSubmitting) return;
    setIsSubmitting(true);
    try {
      await pauseDraft(draft.id);
      toast.success('Draft paused');
    } catch (error: unknown) {
      const axiosError = error as { response?: { data?: { error?: string } } };
      toast.error(axiosError.response?.data?.error || 'Failed to pause draft');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleResume = async () => {
    if (!draft || isSubmitting) return;
    setIsSubmitting(true);
    try {
      await resumeDraft(draft.id);
      toast.success('Resuming draft...');
    } catch (error: unknown) {
      const axiosError = error as { response?: { data?: { error?: string } } };
      toast.error(axiosError.response?.data?.error || 'Failed to resume draft');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleChoiceSubmit = async (
    choiceType: 'pick_order' | 'side',
    value: string,
  ) => {
    if (!draft || isSubmitting) return;
    setIsSubmitting(true);
    try {
      // Don't call setDraft - WebSocket broadcasts state to all clients
      await submitChoice(
        draft.id,
        choiceType,
        value as 'first' | 'second' | 'radiant' | 'dire',
      );
    } catch (error: unknown) {
      const axiosError = error as { response?: { data?: { error?: string } } };
      toast.error(
        axiosError.response?.data?.error || 'Failed to submit choice',
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const getChoiceLabel = (type: 'pick_order' | 'side', value: string) => {
    const labels: Record<string, string> = {
      first: 'First Pick',
      second: 'Second Pick',
      radiant: sides.radiant.label,
      dire: sides.dire.label,
    };
    return labels[value] || value;
  };

  const confirmPendingChoice = async () => {
    if (!pendingChoice) return;
    await handleChoiceSubmit(pendingChoice.type, pendingChoice.value);
    setPendingChoice(null);
  };

  const currentRoundData =
    draft && draft.current_round !== null
      ? draft.rounds[draft.current_round]
      : null;

  const currentPickingTeam = currentRoundData
    ? draft?.draft_teams.find((t) => t.id === currentRoundData.draft_team)
    : null;
  const isMyTurn = currentPickingTeam
    ? currentPickingTeam.captain?.pk === currentUser?.pk ||
      currentPickingTeam.members?.some((m) => m.pk === currentUser?.pk)
    : false;

  const isCaptain = draft?.draft_teams.some(
    (t) => t.captain?.pk === currentUser?.pk,
  );
  const pauseOverlayShown =
    draft?.state === 'paused' ||
    draft?.state === 'resuming' ||
    resumeCountdown !== null;
  // Captain-only turn check for hero grid (fixes #98 - team members shouldn't pick)
  const isMyCaptainTurn = currentPickingTeam?.captain?.pk === currentUser?.pk;
  const myTeam = draft?.draft_teams.find(
    (t) =>
      t.captain?.pk === currentUser?.pk ||
      t.members?.some((m) => m.pk === currentUser?.pk),
  );
  const isOnTeam = !!myTeam;
  // A logged-out viewer is an empty user object (no pk), so every captain/
  // member check above silently resolves false and the UI looks identical to
  // an authenticated spectator. Surface the guest state explicitly (#278).
  const isLoggedIn = !!currentUser?.pk;
  const rollWinnerTeam = draft?.roll_winner ?? null;

  const currentAction = currentRoundData?.action_type;
  const confirmHeroName =
    confirmHeroId !== null
      ? (catalog.getHero(confirmHeroId)?.name ?? 'Unknown Hero')
      : 'this hero';

  const handleChatSuggestionClick = (heroId: number) => {
    if (draft?.state !== 'drafting' || !isMyCaptainTurn) return;
    if (draft.rounds.some((r) => r.hero_id === heroId)) return;
    setConfirmHeroId(heroId);
  };

  return (
    <>
      <Dialog open={open} onOpenChange={(o) => !o && handleClose()}>
        <DialogContent
          className={cn(
            '!fixed !inset-0 !translate-x-0 !translate-y-0 !top-0 !left-0 !max-w-none !w-full !h-full !p-0 !gap-0 !rounded-none !border-0 bg-background overflow-hidden',
            showActivityHeader && 'flex flex-col',
          )}
          showCloseButton={false}
          data-testid="herodraft-modal"
          // Prevent closing from backdrop clicks or escape key - only close via the Close button
          // This prevents issues with AlertDialog interactions triggering Dialog close
          onInteractOutside={(e) => e.preventDefault()}
          onEscapeKeyDown={(e) => e.preventDefault()}
        >
          <VisuallyHidden>
            <DialogTitle>Hero Draft</DialogTitle>
            <DialogDescription>
              Captain's Mode hero draft interface
            </DialogDescription>
          </VisuallyHidden>
          {showActivityHeader && activityHeader}
          <div
            className={cn(
              'relative w-full',
              showActivityHeader ? 'flex-1 min-h-0' : 'h-full',
            )}
            data-testid="herodraft-shell-region"
          >
            {draft && (
              <div
                className="flex flex-col w-full h-full bg-background overflow-hidden"
                data-testid="herodraft-container"
              >
                {/* Top Bar */}
                <DraftTopBar draft={draft} tick={tick} />

                {/* Guest notice during the pre-draft (ready / roll / choose) phases:
                  a logged-out captain would otherwise see no Ready button and no
                  hint as to why (#278). */}
                {!isLoggedIn &&
                  (draft.state === 'waiting_for_captains' ||
                    draft.state === 'rolling' ||
                    draft.state === 'choosing') && (
                    <div
                      className="shrink-0 border-b border-warning/50 bg-warning/10 px-3 py-2 text-center text-xs sm:text-sm text-warning"
                      data-testid="herodraft-guest-notice"
                    >
                      You're not logged in — viewing as a guest. Log in to ready
                      up and draft as a captain.
                    </div>
                  )}

                {/* Pre-draft phases */}
                {draft.state === 'waiting_for_captains' && (
                  <div
                    className="flex-1 flex items-center justify-center"
                    data-testid="herodraft-waiting-phase"
                  >
                    <div className="text-center space-y-4">
                      <h2
                        className="text-2xl font-bold"
                        data-testid="herodraft-waiting-title"
                      >
                        Waiting for Captains
                      </h2>
                      <div
                        className="flex gap-8"
                        data-testid="herodraft-captain-status-list"
                      >
                        {draft.draft_teams.map((team) => (
                          <div
                            key={team.id}
                            className="text-center"
                            data-testid={`herodraft-captain-status-${team.id}`}
                          >
                            <p
                              className="font-semibold"
                              data-testid={`herodraft-captain-name-${team.id}`}
                            >
                              {team.captain
                                ? DisplayName(team.captain)
                                : 'Unknown'}
                            </p>
                            <p
                              className={
                                team.is_ready ? 'text-success' : 'text-warning'
                              }
                              data-testid={`herodraft-ready-status-${team.id}`}
                            >
                              {team.is_ready ? 'Ready' : 'Not Ready'}
                            </p>
                          </div>
                        ))}
                      </div>
                      {isCaptain && !myTeam?.is_ready && (
                        <Button
                          onClick={handleReady}
                          disabled={isSubmitting}
                          data-testid="herodraft-ready-button"
                        >
                          {isSubmitting ? 'Submitting...' : 'Ready'}
                        </Button>
                      )}
                    </div>
                  </div>
                )}

                {draft.state === 'rolling' && (
                  <div
                    className="flex-1 flex items-center justify-center"
                    data-testid="herodraft-rolling-phase"
                  >
                    <div className="text-center space-y-4">
                      <h2
                        className="text-2xl font-bold"
                        data-testid="herodraft-rolling-title"
                      >
                        Both Captains Ready!
                      </h2>
                      <p data-testid="herodraft-rolling-instruction">
                        Click to trigger the coin flip
                      </p>
                      {isCaptain && (
                        <PrimaryButton
                          onClick={handleTriggerRoll}
                          disabled={isSubmitting}
                          data-testid="herodraft-flip-coin-button"
                        >
                          {isSubmitting ? 'Flipping...' : 'Flip Coin'}
                        </PrimaryButton>
                      )}
                    </div>
                  </div>
                )}

                {draft.state === 'choosing' && (
                  <div
                    className="flex-1 flex items-center justify-center"
                    data-testid="herodraft-choosing-phase"
                  >
                    <div className="text-center space-y-4">
                      <h2
                        className="text-2xl font-bold"
                        data-testid="herodraft-flip-winner"
                      >
                        {rollWinnerTeam?.captain
                          ? DisplayName(rollWinnerTeam.captain)
                          : 'Unknown'}{' '}
                        won the flip!
                      </h2>
                      {isCaptain &&
                      myTeam &&
                      rollWinnerTeam?.id === myTeam.id ? (
                        // Winner captain's turn - check if they already made their choice
                        myTeam.is_first_pick !== null ||
                        myTeam.is_radiant !== null ? (
                          // Winner already made their choice, waiting for loser
                          <p data-testid="herodraft-winner-waiting">
                            Waiting for opponent to choose...
                          </p>
                        ) : (
                          <div
                            className="space-y-2"
                            data-testid="herodraft-winner-choices"
                          >
                            <p>Choose your preference:</p>
                            <div
                              className="flex gap-4 justify-center"
                              data-testid="herodraft-choice-buttons"
                            >
                              <SecondaryButton
                                {...choiceOpener(
                                  pendingChoice?.type === 'pick_order' &&
                                    pendingChoice.value === 'first',
                                )}
                                onClick={() =>
                                  setPendingChoice({
                                    type: 'pick_order',
                                    value: 'first',
                                  })
                                }
                                disabled={isSubmitting}
                                data-testid="herodraft-choice-first-pick"
                              >
                                {isSubmitting ? '...' : 'First Pick'}
                              </SecondaryButton>
                              <SecondaryButton
                                {...choiceOpener(
                                  pendingChoice?.type === 'pick_order' &&
                                    pendingChoice.value === 'second',
                                )}
                                onClick={() =>
                                  setPendingChoice({
                                    type: 'pick_order',
                                    value: 'second',
                                  })
                                }
                                disabled={isSubmitting}
                                data-testid="herodraft-choice-second-pick"
                              >
                                {isSubmitting ? '...' : 'Second Pick'}
                              </SecondaryButton>
                              <SecondaryButton
                                {...choiceOpener(
                                  pendingChoice?.type === 'side' &&
                                    pendingChoice.value === 'radiant',
                                )}
                                onClick={() =>
                                  setPendingChoice({
                                    type: 'side',
                                    value: 'radiant',
                                  })
                                }
                                disabled={isSubmitting}
                                data-testid="herodraft-choice-radiant"
                              >
                                {isSubmitting ? '...' : sides.radiant.label}
                              </SecondaryButton>
                              <SecondaryButton
                                {...choiceOpener(
                                  pendingChoice?.type === 'side' &&
                                    pendingChoice.value === 'dire',
                                )}
                                onClick={() =>
                                  setPendingChoice({
                                    type: 'side',
                                    value: 'dire',
                                  })
                                }
                                disabled={isSubmitting}
                                data-testid="herodraft-choice-dire"
                              >
                                {isSubmitting ? '...' : sides.dire.label}
                              </SecondaryButton>
                            </div>
                          </div>
                        )
                      ) : isCaptain &&
                        myTeam &&
                        rollWinnerTeam?.is_first_pick === null &&
                        rollWinnerTeam?.is_radiant === null ? (
                        // Loser captain waits until winner makes their first choice
                        <p data-testid="herodraft-waiting-for-winner">
                          Waiting for{' '}
                          {rollWinnerTeam?.captain
                            ? DisplayName(rollWinnerTeam.captain)
                            : 'winner'}{' '}
                          to choose...
                        </p>
                      ) : isCaptain && myTeam ? (
                        <div
                          className="space-y-2"
                          data-testid="herodraft-loser-choices"
                        >
                          <p>Choose the remaining option:</p>
                          <div
                            className="flex gap-4 justify-center"
                            data-testid="herodraft-remaining-choice-buttons"
                          >
                            {rollWinnerTeam?.is_first_pick === null && (
                              <>
                                <SecondaryButton
                                  {...choiceOpener(
                                    pendingChoice?.type === 'pick_order' &&
                                      pendingChoice.value === 'first',
                                  )}
                                  onClick={() =>
                                    setPendingChoice({
                                      type: 'pick_order',
                                      value: 'first',
                                    })
                                  }
                                  disabled={isSubmitting}
                                  data-testid="herodraft-remaining-first-pick"
                                >
                                  {isSubmitting ? '...' : 'First Pick'}
                                </SecondaryButton>
                                <SecondaryButton
                                  {...choiceOpener(
                                    pendingChoice?.type === 'pick_order' &&
                                      pendingChoice.value === 'second',
                                  )}
                                  onClick={() =>
                                    setPendingChoice({
                                      type: 'pick_order',
                                      value: 'second',
                                    })
                                  }
                                  disabled={isSubmitting}
                                  data-testid="herodraft-remaining-second-pick"
                                >
                                  {isSubmitting ? '...' : 'Second Pick'}
                                </SecondaryButton>
                              </>
                            )}
                            {rollWinnerTeam?.is_radiant === null && (
                              <>
                                <SecondaryButton
                                  {...choiceOpener(
                                    pendingChoice?.type === 'side' &&
                                      pendingChoice.value === 'radiant',
                                  )}
                                  onClick={() =>
                                    setPendingChoice({
                                      type: 'side',
                                      value: 'radiant',
                                    })
                                  }
                                  disabled={isSubmitting}
                                  data-testid="herodraft-remaining-radiant"
                                >
                                  {isSubmitting ? '...' : sides.radiant.label}
                                </SecondaryButton>
                                <SecondaryButton
                                  {...choiceOpener(
                                    pendingChoice?.type === 'side' &&
                                      pendingChoice.value === 'dire',
                                  )}
                                  onClick={() =>
                                    setPendingChoice({
                                      type: 'side',
                                      value: 'dire',
                                    })
                                  }
                                  disabled={isSubmitting}
                                  data-testid="herodraft-remaining-dire"
                                >
                                  {isSubmitting ? '...' : sides.dire.label}
                                </SecondaryButton>
                              </>
                            )}
                          </div>
                        </div>
                      ) : (
                        <WaitingForCaptain
                          rollWinnerTeam={rollWinnerTeam}
                          teams={draft.draft_teams}
                          testId={
                            isOnTeam
                              ? 'herodraft-team-spectating'
                              : 'herodraft-spectating'
                          }
                        />
                      )}
                    </div>
                  </div>
                )}

                {/* Completed draft view - full screen display of teams (when not viewing full draft) */}
                {draft.state === 'completed' && !showFullDraft && (
                  <CompletedDraftView
                    draft={draft}
                    onViewFullDraft={() => setShowFullDraft(true)}
                  />
                )}

                {/* Small screen message - shown below sm breakpoint for in-progress drafts */}
                {(draft.state === 'drafting' ||
                  draft.state === 'paused' ||
                  draft.state === 'resuming') && (
                  <div
                    className="flex-1 flex sm:hidden items-start justify-start p-6"
                    data-testid="herodraft-small-screen-message"
                  >
                    <div className="text-left space-y-2 max-w-xs">
                      <div className="text-3xl">🚧</div>
                      <h2 className="text-lg font-bold text-white">
                        Mobile View Under Construction
                      </h2>
                      <p className="text-muted-foreground text-sm">
                        The mobile draft view is coming soon. Please view this
                        on a tablet or desktop browser for now.
                      </p>
                    </div>
                  </div>
                )}

                {/* Main draft area - hidden on small screens, side-by-side on sm+ */}
                {/* Shows during drafting/paused/resuming, OR when viewing full draft in completed state */}
                {(draft.state === 'drafting' ||
                  draft.state === 'paused' ||
                  draft.state === 'resuming' ||
                  (draft.state === 'completed' && showFullDraft)) && (
                  <div
                    className="flex-1 hidden sm:flex flex-row overflow-hidden"
                    data-testid="herodraft-main-area"
                  >
                    {/* Hero Grid - 50% sm/md, 58% lg, 80% xl */}
                    <div
                      className="basis-1/2 md:basis-1/2 lg:basis-7/12 xl:basis-4/5 h-full min-w-0 overflow-hidden"
                      data-testid="herodraft-hero-grid-container"
                    >
                      <HeroGrid
                        onHeroClick={handleHeroClick}
                        disabled={
                          !isMyCaptainTurn || draft.state !== 'drafting'
                        }
                        showActionButton={isCaptain ?? false}
                        currentAction={
                          draft.state === 'drafting' ? currentAction : undefined
                        }
                        isMyTurn={isMyTurn}
                        canSuggest={
                          chatViewerRole === 'member' &&
                          draft.state === 'drafting'
                        }
                      />
                    </div>

                    {/* Draft Panel - 50% sm/md, 42% lg, 20% xl */}
                    <div
                      className="basis-1/2 md:basis-1/2 lg:basis-5/12 xl:basis-1/5 h-full min-w-0 overflow-auto border-l border-border"
                      data-testid="herodraft-panel-container"
                    >
                      <DraftPanel
                        draft={draft}
                        currentRound={tick?.current_round ?? null}
                      />
                    </div>
                  </div>
                )}

                {/* Bottom toolbar with chat and controls */}
                <div
                  className="h-14 md:h-16 shrink-0 border-t border-border flex items-center px-2 sm:px-4 gap-2 sm:gap-4"
                  data-testid="herodraft-bottom-toolbar"
                >
                  <HeroDraftChat
                    key={draftId}
                    draftState={draft.state}
                    onSuggestionClick={handleChatSuggestionClick}
                  />

                  {/* Right side controls */}
                  <div className="ml-auto flex items-center gap-1 sm:gap-2 shrink-0">
                    {/* Login button - shown to guests so they can authenticate and
                      return straight back to this draft (#278). */}
                    {!isLoggedIn && (
                      <span data-testid="herodraft-login-btn">
                        <LoginButton />
                      </span>
                    )}
                    {/* Pause button - shown during drafting for captains/staff */}
                    {draft.state === 'drafting' &&
                      !pauseOverlayShown &&
                      (isCaptain || canManage) && (
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <PrimaryButton
                              size="sm"
                              onClick={handlePause}
                              disabled={isSubmitting}
                              data-testid="herodraft-pause-btn"
                              className="flex items-center text-xs sm:text-sm"
                            >
                              <Pause className="h-3 w-3 sm:h-4 sm:w-4 sm:mr-2" />
                              <span className="hidden sm:inline">Pause</span>
                            </PrimaryButton>
                          </TooltipTrigger>
                          <TooltipContent>Pause the draft</TooltipContent>
                        </Tooltip>
                      )}
                    {/* View Teams button - shown when viewing full draft on completed state */}
                    {draft.state === 'completed' && showFullDraft && (
                      <PrimaryButton
                        size="sm"
                        onClick={() => setShowFullDraft(false)}
                        data-testid="herodraft-view-teams-btn"
                        className="flex items-center text-xs sm:text-sm"
                      >
                        <Users className="h-3 w-3 sm:h-4 sm:w-4 sm:mr-2" />
                        <span className="hidden sm:inline">View Teams</span>
                      </PrimaryButton>
                    )}
                    <HistoryButton
                      data-testid="herodraft-history-btn"
                      {...historyOpener()}
                      onClick={() => setShowHistoryModal(true)}
                      eventCount={
                        draft.rounds.filter((r) => r.state === 'completed')
                          .length
                      }
                      tooltipText="Draft History"
                      size="sm"
                    />
                    {!embedded && (
                      <PrimaryButton
                        size="sm"
                        onClick={handleClose}
                        data-testid="herodraft-close-btn"
                        className="flex items-center justify-start text-xs sm:text-sm"
                      >
                        <ArrowLeft className="h-3 w-3 sm:h-4 sm:w-4 sm:mr-2" />
                        <span className="hidden sm:inline">
                          Back to Bracket
                        </span>
                      </PrimaryButton>
                    )}
                  </div>
                </div>

                {/* Paused/Resuming overlay - shows during pause and countdown */}
                {(() => {
                  // Use local countdown (not server ticks) to avoid latency issues
                  const countdownValue = resumeCountdown;
                  const showOverlay = pauseOverlayShown;

                  const allCaptainsConnected = draft.draft_teams.every(
                    (t) => t.is_connected,
                  );
                  const canResume = isCaptain || canManage;
                  const isManualPause = draft.is_manual_pause;

                  return (
                    showOverlay && (
                      <div
                        className="absolute inset-x-0 top-0 bottom-12 sm:bottom-14 md:bottom-16 bg-black/70 flex items-center justify-center"
                        data-testid="herodraft-paused-overlay"
                      >
                        <div className="text-center space-y-4">
                          {countdownValue !== null && countdownValue > 0 ? (
                            <>
                              <h2
                                className="text-3xl font-bold text-success"
                                data-testid="herodraft-countdown-title"
                              >
                                Resuming in {countdownValue}...
                              </h2>
                              <p
                                className="text-muted-foreground"
                                data-testid="herodraft-countdown-message"
                              >
                                Get ready!
                              </p>
                            </>
                          ) : (
                            <>
                              <h2
                                className="text-3xl font-bold text-warning"
                                data-testid="herodraft-paused-title"
                              >
                                Draft Paused
                              </h2>
                              <p
                                className="text-muted-foreground"
                                data-testid="herodraft-paused-message"
                              >
                                {isManualPause
                                  ? 'Paused by captain or staff'
                                  : allCaptainsConnected
                                    ? 'Click Resume to continue'
                                    : (() => {
                                        const disconnected =
                                          draft.draft_teams.filter(
                                            (t) => !t.is_connected,
                                          );
                                        if (disconnected.length === 0)
                                          return 'Waiting for reconnect...';
                                        const names = disconnected
                                          .map((t) =>
                                            t.captain
                                              ? DisplayName(t.captain)
                                              : 'captain',
                                          )
                                          .join(' & ');
                                        return `Waiting for ${names} to reconnect...`;
                                      })()}
                              </p>
                              <div className="flex flex-col gap-2 items-center">
                                {canResume && allCaptainsConnected && (
                                  <PrimaryButton
                                    color="green"
                                    onClick={handleResume}
                                    disabled={isSubmitting}
                                    data-testid="herodraft-resume-btn"
                                  >
                                    <Play className="h-4 w-4 mr-2" />
                                    {isSubmitting
                                      ? 'Resuming...'
                                      : 'Resume Draft'}
                                  </PrimaryButton>
                                )}
                                {!allCaptainsConnected && (
                                  <SecondaryButton
                                    onClick={reconnect}
                                    data-testid="herodraft-reconnect-btn"
                                  >
                                    Reconnect
                                  </SecondaryButton>
                                )}
                                {!embedded && (
                                  <SecondaryButton
                                    size="sm"
                                    onClick={handleClose}
                                    data-testid="herodraft-paused-close-btn"
                                  >
                                    <ArrowLeft className="h-4 w-4 mr-2" />
                                    Back to Bracket
                                  </SecondaryButton>
                                )}
                              </div>
                            </>
                          )}
                        </div>
                      </div>
                    )
                  );
                })()}
              </div>
            )}
            {wasKicked && (
              <KickedOverlay embedded={embedded} onClose={handleClose} />
            )}

            {/* Connection status */}
            {!isConnected && !wasKicked && (
              <div
                className="absolute top-2 right-2 bg-destructive/80 text-white px-3 py-2 rounded text-sm flex items-center gap-2"
                data-testid="herodraft-reconnecting"
              >
                <span>{connectionError || 'Reconnecting...'}</span>
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={reconnect}
                  className="hover:bg-destructive"
                  data-testid="herodraft-reconnect-inline-btn"
                >
                  Retry
                </Button>
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* Draft history modal */}
      {draft && (
        <HeroDraftHistoryModal
          open={showHistoryModal}
          onOpenChange={setShowHistoryModal}
          rounds={draft.rounds}
          draftTeams={draft.draft_teams}
        />
      )}

      {/* Confirm pick dialog */}
      <ConfirmDialog
        open={confirmHeroId !== null}
        onOpenChange={(open) => {
          if (!open) {
            setConfirmHeroId(null);
            setSelectedHeroId(null);
          }
        }}
        title={`${currentAction === 'ban' ? 'Ban' : 'Pick'} this hero?`}
        description={`Are you sure you want to ${currentAction} ${confirmHeroName}?`}
        bodyContent={
          confirmHeroId !== null && (
            <div
              className="flex items-center gap-3"
              data-testid="herodraft-confirm-hero"
            >
              <img
                src={
                  catalog.getHero(confirmHeroId)?.iconUrl ??
                  '/placeholder-hero.png'
                }
                alt=""
                className={cn(
                  'size-14 rounded-full border-2 object-cover shadow-lg shadow-black/50',
                  currentAction === 'ban'
                    ? 'border-destructive'
                    : 'border-success',
                )}
              />
              <span className="text-lg font-semibold">{confirmHeroName}</span>
            </div>
          )
        }
        confirmLabel={`Confirm ${currentAction === 'ban' ? 'Ban' : 'Pick'}`}
        variant={currentAction === 'ban' ? 'destructive' : 'default'}
        isLoading={isSubmitting}
        onConfirm={handleConfirmPick}
        contentTestId="herodraft-confirm-dialog"
        titleTestId="herodraft-confirm-title"
        descriptionTestId="herodraft-confirm-description"
        cancelTestId="herodraft-confirm-cancel"
        confirmTestId="herodraft-confirm-submit"
      />

      {/* Confirm choice dialog (for pick order / side selection) */}
      <ConfirmDialog
        open={pendingChoice !== null}
        onOpenChange={(open) => {
          if (!open) setPendingChoice(null);
        }}
        title="Confirm your choice"
        description={
          <>
            Are you sure you want to choose{' '}
            <span className="font-semibold text-white">
              {pendingChoice
                ? getChoiceLabel(pendingChoice.type, pendingChoice.value)
                : ''}
            </span>
            ? This choice cannot be undone.
          </>
        }
        confirmLabel="Confirm"
        variant="default"
        isLoading={isSubmitting}
        onConfirm={confirmPendingChoice}
        contentTestId="herodraft-confirm-choice-dialog"
        titleTestId="herodraft-confirm-choice-title"
        descriptionTestId="herodraft-confirm-choice-description"
        cancelTestId="herodraft-confirm-choice-cancel"
        confirmTestId="herodraft-confirm-choice-submit"
      />
    </>
  );
}
