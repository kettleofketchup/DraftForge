import {
  BarChart3,
  ChevronUp,
  ClipboardPen,
  EyeIcon,
  History,
  Users,
} from 'lucide-react';
import React, {
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router';
import { toast } from 'sonner';
import type { TournamentType } from '~/components/tournament/types';
import { Button } from '~/components/ui/button';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '~/components/ui/collapsible';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '~/components/ui/dialog';
import { Label } from '~/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { DisplayName } from '~/components/user/avatar';
import { useDraftDisplayContext } from '~/features/draft-history/context';
import { DraftHistoryNavigation } from '~/features/draft-history/DraftHistoryNavigation';
import { HistoryHeaderBadge } from '~/features/draft-history/HistoryHeaderBadge';
import { LiveOnlyNotice } from '~/features/draft-history/PinnedDraftViews';
import { selectionForRound } from '~/features/draft-history/selection';
import { useCanManageCurrentTournament } from '~/hooks/useCanManageTournament';
import { getLogger } from '~/lib/logger';
import { cn } from '~/lib/utils';
import {
  draftWsSelectors,
  useDraftWebSocketStore,
} from '~/store/draftWebSocketStore';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import { TEAMS_BUTTONS_WIDTH } from '../constants';
import { DIALOG_CSS_FULLSCREEN } from '../reusable/modal';
import { DraftHistoryButton } from './buttons/DraftHistoryButton';
import { DraftModerationDropdown } from './buttons/DraftModerationDropdown';
import { DraftStyleModal } from './buttons/draftStyleModal';
import { LatestRoundButton } from './buttons/latestButton';
import { NextRoundButton } from './buttons/nextButton';
import { PrevRoundButton } from './buttons/prevButton';
import { ShareDraftButton } from './buttons/shareDraftButton';
import { UndoPickButton } from './buttons/undoPickButton';
import { CompletedTeamDraftView } from './CompletedTeamDraftView';
import { DraftBalanceDisplay } from './draftBalanceDisplay';
import { DraftLobby } from './DraftLobby';
import { DraftRoundView } from './draftRoundView';
import { initDraftHook } from './hooks/initDraftHook';
import { refreshDraftHook } from './hooks/refreshDraftHook';
import { refreshTournamentHook } from './hooks/refreshTournamentHook';
import { useAutoRefreshDraft } from './hooks/useAutoRefreshDraft';
import { useConfirmForceReset } from './hooks/useConfirmForceReset';
import { useDraftLive } from './hooks/useDraftLive';
import { useDraftResetSummary } from './hooks/useDraftResetSummary';
import { isCaptainOf } from './isCaptainOf';
import { LiveTieRollPopup } from './LiveTieRollPopup';
import { DraftRoundIndicator, LiveAutoButtons } from './liveView';
import { tieRollKey } from './TieRollPopup';
import { LiveDraftClockBar } from './timer/DraftClockBar';
import { LiveDraftPauseOverlay } from './timer/DraftPauseOverlay';
import { useTeamDraftTimerProps } from './timer/useTeamDraftTimerProps';
import type { DraftRoundType, DraftType, TieResolution } from './types';
import { deriveDraftIndex, resolveViewedRound } from './utils';
const log = getLogger('DraftModal');
type DraftModalParams = { embedded?: boolean; activityHeader?: ReactNode };
export const DraftModal: React.FC<DraftModalParams> = ({
  embedded = false,
  activityHeader,
}) => {
  const tournament = useUserStore((state) => state.tournament);
  const setTournament = useUserStore((state) => state.setTournament);
  const draft = useUserStore((state) => state.draft);
  const setDraft = useUserStore((state) => state.setDraft);
  const curDraftRound = useUserStore((state) => state.curDraftRound);
  const setCurDraftRound = useUserStore((state) => state.setCurDraftRound);
  const draftIndex = deriveDraftIndex(draft?.draft_rounds, curDraftRound?.pk);
  const setAutoRefreshDraft = useUserStore(
    (state) => state.setAutoRefreshDraft,
  );
  const live = useTournamentStore((state) => state.live);
  const livePolling = useTournamentStore((state) => state.livePolling);
  const autoAdvance = useTournamentStore((state) => state.autoAdvance);
  const setAutoAdvance = useTournamentStore((state) => state.setAutoAdvance);
  const setLive = useTournamentStore((state) => state.setLive);
  const activeTab = useTournamentStore((state) => state.activeTab);
  const [open, setOpen] = useState(live);
  const [draftStyleOpen, setDraftStyleOpen] = useState(false);
  const [footerDrawerOpen, setFooterDrawerOpen] = useState(false);
  const [showFullDraft, setShowFullDraft] = useState(false);
  const [selectedStyle, setSelectedStyle] = useState<
    'snake' | 'normal' | 'shuffle'
  >('snake');
  const [isStarting, setIsStarting] = useState(false);
  const { confirmForce, confirmForceDialog } = useConfirmForceReset();
  const { showResetSummary, resetSummaryDialog } = useDraftResetSummary();
  const [tieResolution, setTieResolution] = useState<TieResolution | null>(
    null,
  );
  const lastTieKeyRef = useRef<string | null>(null);
  const canManage = useCanManageCurrentTournament();
  const currentUser = useUserStore((state) => state.currentUser);
  const timer = useTeamDraftTimerProps(currentUser?.pk, canManage);
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { pk } = useParams<{ pk: string }>();
  const historyContext = useDraftDisplayContext();
  const historyActive = historyContext.mode !== 'live';
  const selectDraftHistory = useTournamentStore((s) => s.selectDraftHistory);
  const clearDraftHistory = useTournamentStore((s) => s.clearDraftHistory);

  // Footer round navigation pins a past round to its committed checkpoint at the moment of navigation;
  // later live pointer changes (undo, re-pick) never rewrite that selection.
  const viewRound = useCallback(
    (round: DraftRoundType) => {
      setCurDraftRound(round);
      if (tournament?.pk == null || draft?.pk == null) return;
      const selection = selectionForRound(round, draft.latest_round);
      if (selection.mode === 'live') {
        clearDraftHistory();
        return;
      }
      setAutoAdvance(false);
      selectDraftHistory({
        tournamentId: tournament.pk,
        draftId: draft.pk,
        runId: draft.history?.active_run_id ?? null,
        pickNumber: round.pick_number ?? null,
        selection,
      });
    },
    [
      setCurDraftRound,
      tournament?.pk,
      draft?.pk,
      draft?.latest_round,
      draft?.history?.active_run_id,
      clearDraftHistory,
      selectDraftHistory,
      setAutoAdvance,
    ],
  );

  const handleStartDraft = async () => {
    if (!tournament?.pk) return;
    setIsStarting(true);
    try {
      await initDraftHook({
        tournament,
        setTournament,
        setDraft,
        curDraftRound,
        setCurDraftRound,
        draftStyle: selectedStyle,
        confirmForce,
        onReport: showResetSummary,
      });
    } finally {
      setIsStarting(false);
    }
  };

  // Initialize the local view before the URL navigation can finish.
  const handleOpenChange = useCallback(
    (isOpen: boolean) => {
      // The Activity iframe must stay on /activity: leaving it drops the
      // Activity credential and lands on website routes that need a cookie login.
      if (embedded) return;
      if (isOpen) setAutoAdvance(true);
      else clearDraftHistory();
      setLive(isOpen);
      setOpen(isOpen);
      if (pk) {
        if (isOpen) {
          // Add /draft to URL when opening.
          navigate(`/tournament/${pk}/teams/draft`, { replace: true });
        } else {
          // Remove /draft from URL when closing.
          navigate(`/tournament/${pk}/teams`, { replace: true });
        }
      }
    },
    [embedded, pk, navigate, setAutoAdvance, setLive, clearDraftHistory],
  );

  // Auto-open modal when ?draft=open is in URL (from share URL)
  useEffect(() => {
    const draftParam = searchParams.get('draft');
    if (draftParam === 'open') {
      setOpen(true);
      // Enable auto-advance when opened via share URL
      setAutoAdvance(true);
      // Remove the param after opening to avoid re-opening on navigation
      searchParams.delete('draft');
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams, setAutoAdvance]);

  // Follow the URL both ways: a close can race the open's still-pending /draft navigation,
  // and an open-only sync would then reopen the modal on /teams.
  useEffect(() => {
    setOpen(live);
  }, [live]);

  const setDraftRoundToLatest = () => {
    const newDraft: DraftRoundType =
      draft?.draft_rounds?.find(
        (round: DraftRoundType) => round.pk === draft?.latest_round,
      ) || ({} as DraftRoundType);

    setCurDraftRound(newDraft);
    log.debug('Set draft round to latest:', { newDraft });
  };

  const onUpdate = useCallback(() => {
    if (livePolling) {
      log.debug('Auto advance is enabled, refreshing draft and tournament');
      refreshDraftHook({ draft, setDraft });
      refreshTournamentHook({ tournament, setTournament });
    }
    if (autoAdvance) {
      setDraftRoundToLatest();
    }
  }, [autoAdvance, draft, setDraft, tournament, setTournament]);

  // WebSocket for real-time draft events
  // Use refs to avoid recreating callback on every render
  const tournamentRef = useRef(tournament);
  const curDraftRoundRef = useRef(curDraftRound);
  const autoAdvanceRef = useRef(autoAdvance);

  useEffect(() => {
    tournamentRef.current = tournament;
  }, [tournament]);

  useEffect(() => {
    curDraftRoundRef.current = curDraftRound;
  }, [curDraftRound]);

  useEffect(() => {
    autoAdvanceRef.current = autoAdvance;
  }, [autoAdvance]);

  // Handle draft state updates directly from WebSocket (avoids API calls)
  const handleDraftStateUpdate = useCallback(
    (wsState: unknown) => {
      // Cast to DraftType - the backend sends matching structure
      // Note: Backend now includes tournament with teams in the WebSocket payload
      const draftState = wsState as DraftType & { tournament?: TournamentType };
      log.debug('WebSocket draft state update:', draftState);

      // Update the draft in the store
      setDraft(draftState);

      // CRITICAL: Update tournament synchronously if included in WebSocket payload
      // This ensures teams data is updated atomically with draft state
      if (draftState.tournament) {
        log.debug('WebSocket includes tournament data, updating synchronously');
        // Merge with existing tournament to preserve fields not in the payload
        const currentTournament = tournamentRef.current;
        const mergedTournament = {
          ...currentTournament,
          ...draftState.tournament,
          // Preserve draft reference from the new draft state
          draft: draftState,
        };
        setTournament(mergedTournament as TournamentType);
      }

      const force = useDraftWebSocketStore.getState().forceJumpToRoundPk;
      const result = resolveViewedRound(
        draftState.draft_rounds ?? [],
        curDraftRoundRef.current,
        {
          autoAdvance: autoAdvanceRef.current,
          latestRoundPk: draftState.latest_round,
          forceJumpToRoundPk: force,
        },
      );
      if (result.round) setCurDraftRound(result.round);
      if (result.moved) {
        toast.info(
          `${result.moved.captain ? DisplayName(result.moved.captain) : 'Captain'}'s pick moved to #${result.moved.pickNumber}`,
        );
      }
      if (force != null) useDraftWebSocketStore.getState().clearForceJump();

      // Fallback: refresh tournament if not included in WebSocket payload
      if (!draftState.tournament) {
        const currentTournament = tournamentRef.current;
        if (currentTournament?.pk) {
          log.debug('WebSocket missing tournament data, fetching via API');
          refreshTournamentHook({
            tournament: currentTournament,
            setTournament,
          });
        }
      }
    },
    [setDraft, setCurDraftRound, setTournament],
  );

  // Fallback refresh for when draft state is not included in WebSocket message
  const handleWebSocketRefresh = useCallback(async () => {
    const currentTournament = tournamentRef.current;
    const currentDraftRound = curDraftRoundRef.current;
    if (currentTournament?.pk) {
      log.debug('WebSocket triggered refresh (fallback)');
      await refreshTournamentHook({
        tournament: currentTournament,
        setTournament,
        setDraft,
        curDraftRound: currentDraftRound,
        setCurDraftRound,
      });
    }
  }, [setTournament, setDraft, setCurDraftRound]);

  // WebSocket store state
  const wsStatus = useDraftWebSocketStore((s) => s.status);
  const wsConnected = useDraftWebSocketStore(draftWsSelectors.isConnected);
  const draftEvents = useDraftWebSocketStore((s) => s.events);
  const wsDraftState = useDraftWebSocketStore((s) => s.draftState);
  const hasNewEvent = useDraftWebSocketStore((s) => s.hasNewEvent);
  const clearNewEventFlag = useDraftWebSocketStore((s) => s.clearNewEventFlag);
  const pendingTieResolution = useDraftWebSocketStore(
    (s) => s.pendingTieResolution,
  );
  const wsConnect = useDraftWebSocketStore((s) => s.connect);
  const wsDisconnect = useDraftWebSocketStore((s) => s.disconnect);
  const startHeartbeat = useDraftWebSocketStore((s) => s.startHeartbeat);
  const stopHeartbeat = useDraftWebSocketStore((s) => s.stopHeartbeat);

  const isMyselfCaptain = isCaptainOf(tournament?.teams, currentUser?.pk);
  useEffect(() => {
    if (wsConnected && isMyselfCaptain) {
      startHeartbeat();
      return () => stopHeartbeat();
    }
  }, [wsConnected, isMyselfCaptain, startHeartbeat, stopHeartbeat]);

  // Connect/disconnect WebSocket based on modal open state and draft availability
  useEffect(() => {
    if (!open || !draft?.pk) return;

    wsConnect(draft.pk);

    return () => {
      wsDisconnect();
    };
  }, [open, draft?.pk, wsConnect, wsDisconnect]);

  // React to WebSocket draft state updates
  useEffect(() => {
    if (wsDraftState) {
      handleDraftStateUpdate(wsDraftState);
    }
  }, [wsDraftState, handleDraftStateUpdate]);

  // Show the tie roll popup when pendingTieResolution is set in the WS store.
  // Set from two paths: HTTP response (choosePlayerHook) and live WS draft_event.
  // NOT set from initial_events, so historical tie_rolls don't re-trigger on remount.
  useEffect(() => {
    if (!pendingTieResolution) return;
    useDraftWebSocketStore.getState().clearPendingTieResolution();
    // The picker gets the same roll from the HTTP response and the WS event.
    const key = tieRollKey(pendingTieResolution);
    if (key === lastTieKeyRef.current) return;
    lastTieKeyRef.current = key;
    setTieResolution(pendingTieResolution);
  }, [pendingTieResolution]);
  const dismissTie = useCallback(() => setTieResolution(null), []);

  // Auto-advance to latest round when latest_round changes and autoAdvance is enabled
  // Uses primitive value (draft?.latest_round) to avoid infinite loops from object reference changes
  useEffect(() => {
    if (autoAdvance && draft?.latest_round) {
      setDraftRoundToLatest();
    }
  }, [draft?.latest_round, autoAdvance]);

  // Only use polling as fallback when WebSocket is not connected
  const draftLiveOptions = useMemo(
    () => ({
      enabled: open && !!tournament?.draft?.pk && livePolling && !wsConnected,
      interval: 3000, // Poll every 3 seconds when modal is open and WS disconnected
      onUpdate,
    }),
    [open, tournament?.draft?.pk, livePolling, wsConnected, onUpdate],
  );

  const { isPolling, forceRefresh } = useDraftLive(draftLiveOptions);

  // Auto-refresh draft only as fallback when WebSocket is disconnected
  // Note: wsConnected is now read from store internally
  const { refresh: autoRefreshDraft } = useAutoRefreshDraft({
    enabled: open,
    curDraftRound,
    draft,
    setDraft,
    interval: 5000, // Fallback polling interval when WebSocket disconnected
  });

  // Store refresh function in userStore so other components can access it
  useEffect(() => {
    setAutoRefreshDraft(autoRefreshDraft);
    return () => setAutoRefreshDraft(null);
  }, [autoRefreshDraft, setAutoRefreshDraft]);

  const goToLatestRound = async () => {
    if (!draft) return;
    if (!draft.draft_rounds) return;

    const newDraft: DraftRoundType =
      draft?.draft_rounds?.find(
        (round: DraftRoundType) => round.pk === draft?.latest_round,
      ) || ({} as DraftRoundType);

    clearDraftHistory();
    setCurDraftRound(newDraft);
    log.debug('Set draft round to latest:', { newDraft });
  };

  const prevRound = async () => {
    if (!draft) return;
    if (!draft.draft_rounds) return;
    log.debug('Prev Round');
    log.debug('Current Index', draftIndex, draft.draft_rounds.length);
    const i = draftIndex;

    if (i > 0) {
      log.debug('Setting new round', draftIndex, draft.draft_rounds.length);
      viewRound(draft.draft_rounds[i - 1]);
    }
  };

  const nextRound = async () => {
    if (!draft) return;
    if (!draft.draft_rounds) return;
    const i = draftIndex;
    log.debug('Next Round');
    log.debug('Current Index', draftIndex, draft.draft_rounds.length);
    if (i < draft.draft_rounds.length - 1) {
      log.debug('Setting new round', i + 1, draft.draft_rounds.length);
      viewRound(draft?.draft_rounds?.[i + 1] || ({} as DraftRoundType));
    } else {
      log.debug('Already at the last round');
    }
    log.debug('Current round after update:', curDraftRound);
  };

  // Track if we've initialized for this draft to avoid duplicate init in Strict Mode
  const initializedDraftPk = useRef<number | null>(null);

  // Initialize draft data when tournament.draft becomes available
  // Goes directly to latest round if autoAdvance is enabled
  useEffect(() => {
    // Skip initialization if tournament or draft not loaded yet
    if (!tournament?.pk || !tournament?.draft?.pk) {
      return;
    }

    // Skip if already initialized for this draft
    if (initializedDraftPk.current === tournament.draft.pk) {
      return;
    }

    log.debug('Initializing draft data from tournament:', tournament.draft.pk);
    initializedDraftPk.current = tournament.draft.pk;

    const draftData = tournament.draft;
    setDraft(draftData);

    // Only set current round if draft_rounds exist and has at least one round
    if (draftData.draft_rounds && draftData.draft_rounds.length > 0) {
      // If autoAdvance is enabled, go directly to latest round
      // This avoids the initial → auto-advance double render
      if (autoAdvance && draftData.latest_round) {
        const latestRound = draftData.draft_rounds.find(
          (r: DraftRoundType) => r.pk === draftData.latest_round,
        );
        if (latestRound) {
          setCurDraftRound(latestRound);
          log.debug('Initialized directly to latest round:', latestRound.pk);
          return;
        }
      }
      // Default: start at first round
      setCurDraftRound(draftData.draft_rounds[0]);
      log.debug('Set initial draft round:', draftData.draft_rounds[0]);
    } else {
      log.debug('No draft rounds available yet');
      setCurDraftRound({} as DraftRoundType);
    }
  }, [tournament?.pk, tournament?.draft?.pk, autoAdvance]);

  // Log modal state changes for debugging live updates
  useEffect(() => {
    if (open) {
      log.debug('Draft modal opened - live updates should start');
    } else {
      log.debug('Draft modal closed - live updates should stop');
    }
  }, [open]);

  const wsDraftCompleted = useDraftWebSocketStore(
    draftWsSelectors.isDraftCompleted,
  );
  const hasWsDraftState = useDraftWebSocketStore((s) => s.draftState !== null);
  const localDraftCompleted =
    (draft?.draft_rounds?.length ?? 0) > 0 &&
    draft?.draft_rounds?.every((r) => r.choice != null) === true;
  const isDraftCompleted = hasWsDraftState
    ? wsDraftCompleted
    : localDraftCompleted;

  const mainView = () => {
    // Show start draft UI when no draft exists
    if (!draft || !draft.pk) {
      if (embedded || !canManage) {
        return (
          <div className="flex-1 flex items-center justify-center">
            <div className="text-center space-y-2">
              <h2 className="text-xl font-bold">Draft Not Started</h2>
              <p className="text-muted-foreground">
                Waiting for tournament staff to start the team draft.
              </p>
            </div>
          </div>
        );
      }

      return (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center space-y-6 max-w-md">
            <div>
              <h2 className="text-xl font-bold">Start Team Draft</h2>
              <p className="text-muted-foreground mt-1">
                Select a draft style and start the team draft.
              </p>
            </div>

            <div className="space-y-2 text-left">
              <Label className="text-sm font-medium">Draft Style</Label>
              <Select
                value={selectedStyle}
                onValueChange={(v) =>
                  setSelectedStyle(v as 'snake' | 'normal' | 'shuffle')
                }
              >
                <SelectTrigger className="w-full !h-auto py-3 !whitespace-normal [&_[data-slot=select-value]]:!line-clamp-none inset-ring inset-ring-primary/30 border-primary/20 hover:inset-ring-primary/50">
                  <SelectValue placeholder="Select draft style" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="snake" className="py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-medium">Snake Draft</span>
                      <span className="text-xs text-muted-foreground">
                        1st, 2nd, 3rd, 4th, 4th, 3rd, 2nd, 1st...
                      </span>
                    </div>
                  </SelectItem>
                  <SelectItem value="normal" className="py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-medium">Normal Draft</span>
                      <span className="text-xs text-muted-foreground">
                        1st, 2nd, 3rd, 4th, 1st, 2nd, 3rd, 4th...
                      </span>
                    </div>
                  </SelectItem>
                  <SelectItem value="shuffle" className="py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-medium">Shuffle Draft</span>
                      <span className="text-xs text-muted-foreground">
                        Lowest MMR team picks first, recalculated each round
                      </span>
                    </div>
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <PrimaryButton
              onClick={handleStartDraft}
              className="w-full"
              disabled={isStarting}
              data-testid="start-draft-button"
            >
              <ClipboardPen className="h-4 w-4 mr-2" />
              Start Draft
            </PrimaryButton>
          </div>
        </div>
      );
    }

    if (timer.showLobby) {
      return (
        <DraftLobby
          draftPk={draft.pk}
          teams={tournament?.teams ?? []}
          currentUserPk={currentUser?.pk}
          isStaff={canManage}
        />
      );
    }

    // Show completed team draft view when draft is complete and not viewing full draft
    if (isDraftCompleted && !showFullDraft && !historyActive) {
      return (
        <CompletedTeamDraftView
          teams={tournament?.teams || []}
          organizationId={tournament?.organization_pk ?? undefined}
          leaguePk={tournament?.league_pk ?? null}
          rounds={draft?.draft_rounds ?? []}
        />
      );
    }

    return (
      <div className="flex flex-col draft-split:h-full">
        {historyActive ? (
          <div className="shrink-0 px-2 pt-2 md:px-4">
            <LiveOnlyNotice>
              The clock, connection status and draft balance are live-only and
              are not shown for recorded checkpoints.
            </LiveOnlyNotice>
          </div>
        ) : (
          <>
            <div className="shrink-0 draft-stacked:sticky draft-stacked:z-30 draft-stacked:rounded-lg draft-stacked:bg-background draft-stacked:shadow-lg max-md:-top-2 md:-top-4">
              <LiveDraftClockBar {...timer.clockBarProps} />
            </div>
            <div className="shrink-0">
              <DraftBalanceDisplay />
            </div>
          </>
        )}
        <div className="flex flex-col draft-split:flex-1 draft-split:min-h-0">
          <DraftRoundView />
        </div>
      </div>
    );
  };

  const draftDialogButton = () => {
    // Check if user is a captain of any team in this tournament
    const isCaptain = isCaptainOf(tournament?.teams, currentUser?.pk);

    // Determine button styling and label based on draft state and user role
    let buttonLabel: string;
    let buttonLabelMobile: string;
    let buttonIcon: React.ReactNode;
    let tooltipText: string;
    let testId: string;

    if (isDraftCompleted) {
      buttonLabel = 'View Completed Team Draft';
      buttonLabelMobile = 'Draft';
      buttonIcon = <EyeIcon />;
      tooltipText = 'View the completed team draft results';
      testId = 'viewCompletedTeamDraftButton';
    } else if (canManage) {
      buttonLabel = 'Open draft';
      buttonLabelMobile = 'Draft';
      buttonIcon = <ClipboardPen />;
      tooltipText = 'Open the team draft';
      testId = 'startTeamDraftButton';
    } else if (isCaptain) {
      buttonLabel = 'Live Team Draft';
      buttonLabelMobile = 'Draft';
      buttonIcon = <EyeIcon />;
      tooltipText = 'Watch the live team draft in progress';
      testId = 'liveTeamDraftButton';
    } else {
      buttonLabel = 'View Team Draft';
      buttonLabelMobile = 'Draft';
      buttonIcon = <EyeIcon />;
      tooltipText = 'View the team draft (read-only)';
      testId = 'viewTeamDraftButton';
    }

    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <DialogTrigger asChild>
            <PrimaryButton
              className={cn(
                `flex-1 sm:flex-none sm:w-[${TEAMS_BUTTONS_WIDTH}]`,
              )}
              data-testid={testId}
            >
              {buttonIcon}
              <span className="sm:hidden">{buttonLabelMobile}</span>
              <span className="hidden sm:inline">{buttonLabel}</span>
            </PrimaryButton>
          </DialogTrigger>
        </TooltipTrigger>
        <TooltipContent>
          <p>{tooltipText}</p>
        </TooltipContent>
      </Tooltip>
    );
  };

  const choiceButtons = () => {
    return (
      <div className="w-full flex gap-2 sm:gap-4 justify-center">
        <PrevRoundButton goToPrevRound={prevRound} />
        <LatestRoundButton goToLatestRound={goToLatestRound} />
        <NextRoundButton goToNextRound={nextRound} />
      </div>
    );
  };
  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      {draftDialogButton()}

      <DialogContent
        className={cn(DIALOG_CSS_FULLSCREEN)}
        closeButtonVariant="destructive"
        closeButtonTestId="close-draft-modal"
        showCloseButton={!embedded}
      >
        {/* Visually hidden but accessible title */}
        <DialogHeader className="sr-only">
          <DialogTitle>Tournament Draft</DialogTitle>
          <DialogDescription>Drafting Teams</DialogDescription>
        </DialogHeader>

        {/* Full screen layout */}
        <div className="flex flex-col h-full w-full overflow-hidden">
          {embedded && activityHeader}
          {/* Top bar: Live/Auto buttons left, Draft round centered */}
          <div className="flex items-center justify-between px-4 py-2 border-b border-border shrink-0">
            {historyContext.mode === 'live' ? (
              <>
                <LiveAutoButtons isPolling={livePolling} />
                <DraftRoundIndicator />
              </>
            ) : (
              <>
                <HistoryHeaderBadge context={historyContext} />
                <h3 className="text-base font-semibold">Draft</h3>
              </>
            )}
            {/* Spacer to balance (close button is on right) */}
            <div className="w-[120px]" />
          </div>

          {/* Main content area; the pause overlay covers only this, leaving the footer usable */}
          <div className="relative flex-1 min-h-0 flex flex-col">
            {!historyActive && (
              <LiveDraftPauseOverlay {...timer.pauseOverlayProps} />
            )}
            <div className="flex-1 overflow-auto p-2 md:p-4">
              {draft?.pk && !timer.showLobby && <DraftHistoryNavigation />}
              {mainView()}
            </div>
          </div>

          {/* Footer - fixed at bottom, hidden when no draft */}
          {draft?.pk && (
            <div className="shrink-0 border-t border-border bg-background/95 backdrop-blur">
              {/* Mobile Footer Drawer */}
              <div className="md:hidden">
                <Collapsible
                  open={footerDrawerOpen}
                  onOpenChange={setFooterDrawerOpen}
                >
                  {/* Top row: Moderation (always visible) + Navigation + Actions toggle */}
                  <div className="flex flex-wrap items-center justify-between p-2 gap-2">
                    {/* Moderation actions - always visible on left (staff only) */}
                    {canManage ? (
                      <div className="flex items-center gap-1 shrink-0">
                        {!embedded && (
                          <DraftModerationDropdown
                            onOpenDraftStyleModal={() =>
                              setDraftStyleOpen(true)
                            }
                          />
                        )}
                        <UndoPickButton />
                      </div>
                    ) : (
                      /* Spacer for non-staff */
                      <div className="w-0" />
                    )}
                    {/* Navigation buttons in center */}
                    <div className="flex-1 flex justify-center">
                      {choiceButtons()}
                    </div>
                    {/* Actions dropdown toggle on right */}
                    <CollapsibleTrigger asChild>
                      <Button
                        variant="outline"
                        size="icon-mobile"
                        touch
                        className="shrink-0"
                        aria-label="More"
                      >
                        <ChevronUp
                          className={cn(
                            'h-4 w-4 transition-transform',
                            footerDrawerOpen && 'rotate-180',
                          )}
                        />
                        <span className="hidden sm:inline">More</span>
                      </Button>
                    </CollapsibleTrigger>
                  </div>
                  {/* Expandable actions drawer - non-moderation actions only */}
                  <CollapsibleContent className="border-t border-border bg-muted/50 p-4">
                    <div className="flex flex-wrap gap-2 justify-center">
                      {/* Toggle between completed view and full draft when draft is complete */}
                      {isDraftCompleted && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setShowFullDraft(!showFullDraft)}
                        >
                          {showFullDraft ? (
                            <>
                              <Users className="h-4 w-4 mr-2" />
                              View Teams
                            </>
                          ) : (
                            <>
                              <History className="h-4 w-4 mr-2" />
                              View Full Draft
                            </>
                          )}
                        </Button>
                      )}
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <SecondaryButton
                            onClick={() => setDraftStyleOpen(true)}
                          >
                            <BarChart3 className="h-4 w-4 mr-2" />
                            Stats
                          </SecondaryButton>
                        </TooltipTrigger>
                        <TooltipContent>
                          View Draft Balance Stats
                        </TooltipContent>
                      </Tooltip>
                      <DraftHistoryButton
                        events={draftEvents}
                        hasNewEvent={hasNewEvent}
                        onViewed={clearNewEventFlag}
                      />
                      {!embedded && <ShareDraftButton />}
                    </div>
                  </CollapsibleContent>
                </Collapsible>
              </div>

              {/* Desktop Footer */}
              <div className="hidden md:flex w-full items-center justify-between gap-4 p-3">
                <div className="flex items-center gap-2">
                  {/* Moderation actions - only visible to staff */}
                  {!embedded && (
                    <DraftModerationDropdown
                      onOpenDraftStyleModal={() => setDraftStyleOpen(true)}
                    />
                  )}
                  <UndoPickButton />
                  {/* Balance stats - visible to everyone */}
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <SecondaryButton onClick={() => setDraftStyleOpen(true)}>
                        <BarChart3 className="h-4 w-4 mr-2" />
                        Stats
                      </SecondaryButton>
                    </TooltipTrigger>
                    <TooltipContent>View Draft Balance Stats</TooltipContent>
                  </Tooltip>
                </div>
                {choiceButtons()}
                <div className="flex items-center gap-2">
                  {/* Toggle between completed view and full draft when draft is complete */}
                  {isDraftCompleted && (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setShowFullDraft(!showFullDraft)}
                        >
                          {showFullDraft ? (
                            <>
                              <Users className="h-4 w-4 mr-2" />
                              View Teams
                            </>
                          ) : (
                            <>
                              <History className="h-4 w-4 mr-2" />
                              View Full Draft
                            </>
                          )}
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>
                        {showFullDraft
                          ? 'View team summary cards'
                          : 'View full draft history'}
                      </TooltipContent>
                    </Tooltip>
                  )}
                  <DraftHistoryButton
                    events={draftEvents}
                    hasNewEvent={hasNewEvent}
                    onViewed={clearNewEventFlag}
                  />
                  {!embedded && <ShareDraftButton />}
                </div>
              </div>
            </div>
          )}
        </div>

        {tieResolution && (
          <LiveTieRollPopup
            key={tieRollKey(tieResolution)}
            tie={tieResolution}
            teams={(tournament?.teams ?? []).map((t) => ({
              id: t.pk ?? -1,
              captain: t.captain ?? null,
            }))}
            clockHeld={timer.clockBarProps.timerEnabled}
            onDone={dismissTie}
          />
        )}

        {/* Externally controlled Draft Style Modal */}
        <DraftStyleModal
          readOnly={embedded}
          externalOpen={draftStyleOpen}
          onExternalOpenChange={setDraftStyleOpen}
          showTrigger={false}
        />
        {confirmForceDialog}
        {resetSummaryDialog}
      </DialogContent>
    </Dialog>
  );
};
