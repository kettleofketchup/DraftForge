import { useQueryClient } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight, History, Radio } from 'lucide-react';
import { useCallback, useEffect, useRef, type KeyboardEvent } from 'react';
import { useSearchParams } from 'react-router';
import { Badge } from '~/components/ui/badge';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { getLogger } from '~/lib/logger';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import { returnToLive, useDraftDisplayContext } from './context';
import { HistoricalUnavailableNotice } from './PinnedDraftViews';
import {
  draftHistoryKeys,
  draftHistoryPageOptions,
  seedCheckpointFromPage,
  useDraftHistory,
} from './queries';
import type { DraftHistoryPage, DraftRun, PageCheckpoint } from './schemas';
import {
  boundPin,
  checkpointLabel,
  firstRecordedCheckpoint,
  pageCursorFor,
  supersededIds,
} from './selection';

const log = getLogger('DraftHistoryNavigation');

export const HISTORY_RUN_PARAM = 'history_run';
export const CHECKPOINT_PARAM = 'checkpoint';

const formatTime = (iso: string): string =>
  new Date(iso).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });

function runLabel(run: DraftRun): string {
  const started = `Run started ${formatTime(run.recorded_at)}`;
  const suffix = [
    run.is_active ? 'current' : null,
    run.origin === 'resumed_at_rollout' ? 'resumed at rollout' : null,
  ].filter(Boolean);
  return suffix.length ? `${started} (${suffix.join(', ')})` : started;
}

const selectClass =
  'h-8 max-w-full rounded-md border border-field-quiet bg-background px-2 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

/** Run/checkpoint navigation for the team draft; live socket updates never change its selection. */
export function DraftHistoryNavigation() {
  const queryClient = useQueryClient();
  const tournamentId = useUserStore((s) => s.tournament?.pk ?? null);
  const draftId = useUserStore((s) => s.draft?.pk ?? null);
  const activeRunId = useUserStore(
    (s) => s.draft?.history?.active_run_id ?? null,
  );
  const latestSequence = useUserStore(
    (s) => s.draft?.history?.latest_sequence ?? null,
  );
  const pin = useTournamentStore((s) => s.draftHistory);
  const selectDraftHistory = useTournamentStore((s) => s.selectDraftHistory);
  const setAutoAdvance = useTournamentStore((s) => s.setAutoAdvance);
  const context = useDraftDisplayContext();
  const [searchParams, setSearchParams] = useSearchParams();
  const bound = boundPin(pin, tournamentId, draftId);

  const current = context.mode === 'pinned' ? context.checkpoint : null;
  const runId = current?.run_id ?? bound?.runId ?? activeRunId;
  const cursor = current ? pageCursorFor(current.sequence) : 0;
  const page = useDraftHistory(
    draftId,
    runId,
    cursor,
    (current != null || context.mode === 'unavailable') && draftId != null,
  ).data;

  const choose = useCallback(
    (checkpoint: PageCheckpoint, source: DraftHistoryPage) => {
      if (tournamentId == null || draftId == null) return;
      seedCheckpointFromPage(queryClient, draftId, source, checkpoint);
      setAutoAdvance(false);
      selectDraftHistory({
        tournamentId,
        draftId,
        runId: checkpoint.run_id,
        pickNumber: checkpoint.pick_number,
        selection: { mode: 'pinned', checkpointId: checkpoint.id },
      });
    },
    [queryClient, tournamentId, draftId, selectDraftHistory, setAutoAdvance],
  );

  /** Selects `sequence` from `run`, falling back to the loaded page's last checkpoint. */
  const goTo = useCallback(
    async (run: string | null, sequence: number) => {
      if (draftId == null) return;
      const requestFor = { tournamentId, draftId };
      try {
        const loaded = await queryClient.fetchQuery(
          draftHistoryPageOptions(draftId, run, pageCursorFor(sequence)),
        );
        const now = useUserStore.getState();
        if (
          now.tournament?.pk !== requestFor.tournamentId ||
          now.draft?.pk !== requestFor.draftId
        )
          return;
        const target =
          loaded?.checkpoints.find((c) => c.sequence === sequence) ??
          loaded?.checkpoints.at(-1);
        if (loaded && target) choose(target, loaded);
      } catch (error) {
        log.warn('draft_history_page_failed', { draft_id: draftId, error });
      }
    },
    [queryClient, draftId, tournamentId, choose],
  );

  // Live updates refresh run lists and sequence bounds only; the selected checkpoint is immutable.
  useEffect(() => {
    if (draftId == null || latestSequence == null) return;
    void queryClient.invalidateQueries({
      queryKey: draftHistoryKeys.draft(draftId),
    });
  }, [queryClient, draftId, latestSequence]);

  // Deep link: resolve ?history_run=&checkpoint= for the first draft this view shows only;
  // a later tournament or draft never inherits the earlier one's link.
  const linkedFor = useRef<string | null>(null);
  // The deep-linked checkpoint until the store pins it, so the URL keeps it meanwhile.
  const linkedCheckpoint = useRef<string | null>(null);
  useEffect(() => {
    if (tournamentId == null || draftId == null) return;
    const key = `${tournamentId}:${draftId}`;
    if (linkedFor.current === key) return;
    const firstDraft = linkedFor.current == null;
    linkedFor.current = key;
    if (!firstDraft) return;
    const checkpointId = searchParams.get(CHECKPOINT_PARAM);
    if (!checkpointId) return;
    linkedCheckpoint.current = checkpointId;
    setAutoAdvance(false);
    selectDraftHistory({
      tournamentId,
      draftId,
      runId: searchParams.get(HISTORY_RUN_PARAM),
      pickNumber: null,
      selection: { mode: 'pinned', checkpointId },
    });
  }, [tournamentId, draftId, searchParams, selectDraftHistory, setAutoAdvance]);

  // Keep the URL in step with the pinned checkpoint so it can be shared and reloaded.
  const pinnedId =
    bound?.selection.mode === 'pinned' ? bound.selection.checkpointId : null;
  const pinnedRun = bound?.runId ?? null;
  useEffect(() => {
    if (linkedFor.current == null) return;
    const urlCheckpoint = searchParams.get(CHECKPOINT_PARAM);
    if (pinnedId != null) linkedCheckpoint.current = null;
    else if (urlCheckpoint && urlCheckpoint === linkedCheckpoint.current)
      return;
    const urlRun = searchParams.get(HISTORY_RUN_PARAM);
    if (urlCheckpoint === pinnedId && urlRun === pinnedRun) return;
    if (pinnedId == null && urlCheckpoint == null && urlRun == null) return;
    const next = new URLSearchParams(searchParams);
    if (pinnedId) next.set(CHECKPOINT_PARAM, pinnedId);
    else next.delete(CHECKPOINT_PARAM);
    if (pinnedId && pinnedRun) next.set(HISTORY_RUN_PARAM, pinnedRun);
    else next.delete(HISTORY_RUN_PARAM);
    setSearchParams(next, { replace: true });
  }, [pinnedId, pinnedRun, searchParams, setSearchParams]);

  if (draftId == null) return null;

  if (context.mode === 'live') {
    if (!activeRunId || !latestSequence) return null;
    return (
      <div className="flex justify-end px-2 pt-2 md:px-4">
        <SecondaryButton
          size="sm"
          onClick={() => void goTo(activeRunId, latestSequence)}
          data-testid="browse-draft-history"
        >
          <History className="mr-2 h-4 w-4" aria-hidden />
          Browse draft history
        </SecondaryButton>
      </div>
    );
  }

  const checkpoints = page?.checkpoints ?? [];
  const superseded = supersededIds(checkpoints);
  const firstRecorded =
    context.mode === 'unavailable'
      ? firstRecordedCheckpoint(checkpoints)
      : undefined;
  const runs = page?.runs ?? [];
  const selectedRun = runs.find((r) => r.id === current?.run_id);
  const lastSequence = selectedRun?.latest_sequence ?? current?.sequence ?? 0;
  const hasPrev = current != null && current.sequence > 1;
  const hasNext = current != null && current.sequence < lastSequence;
  const prev = () => current && void goTo(current.run_id, current.sequence - 1);
  const next = () => current && void goTo(current.run_id, current.sequence + 1);
  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.target instanceof HTMLSelectElement) return;
    if (e.key === 'ArrowLeft' && hasPrev) {
      e.preventDefault();
      prev();
    } else if (e.key === 'ArrowRight' && hasNext) {
      e.preventDefault();
      next();
    }
  };

  return (
    <section
      aria-label="Draft history"
      onKeyDown={onKeyDown}
      className="mx-2 mt-2 flex flex-col gap-2 rounded-lg border border-border bg-muted/20 p-2 md:mx-4 md:p-3"
      data-testid="draft-history-navigation"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline">
            <History className="mr-1 h-3 w-3" aria-hidden />
            Draft history
          </Badge>
          {runs.length > 1 && current && (
            <label className="flex items-center gap-1 text-xs">
              <span className="sr-only">Draft run</span>
              <select
                className={selectClass}
                value={current.run_id}
                aria-label="Draft run"
                data-testid="draft-history-run"
                onChange={(e) => {
                  const run = runs.find((r) => r.id === e.target.value);
                  if (run?.latest_sequence)
                    void goTo(run.id, run.latest_sequence);
                }}
              >
                {runs.map((run) => (
                  <option key={run.id} value={run.id}>
                    {runLabel(run)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <PrimaryButton
          size="sm"
          onClick={returnToLive}
          data-testid="draft-history-return-live"
        >
          <Radio className="mr-2 h-4 w-4" aria-hidden />
          Return to live
        </PrimaryButton>
      </div>

      {context.mode === 'unavailable' && (
        <HistoricalUnavailableNotice
          reason={context.reason}
          pickNumber={context.pickNumber}
        >
          {firstRecorded && page && (
            <SecondaryButton
              size="sm"
              onClick={() => choose(firstRecorded, page)}
              data-testid="draft-history-first-recorded"
            >
              View first recorded pick
            </SecondaryButton>
          )}
        </HistoricalUnavailableNotice>
      )}
      {context.mode === 'loading' && (
        <p role="status" className="text-xs text-muted-foreground">
          Loading recorded checkpoint…
        </p>
      )}

      {current && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <SecondaryButton
              size="icon-mobile-sm"
              onClick={prev}
              disabled={!hasPrev}
              aria-label="Previous checkpoint"
              data-testid="draft-history-prev"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden />
              <span className="hidden sm:inline">Previous</span>
            </SecondaryButton>
            <label className="flex min-w-0 flex-1 items-center gap-1 text-xs">
              <span className="sr-only">Checkpoint</span>
              <select
                className={`${selectClass} w-full`}
                value={current.id}
                aria-label="Checkpoint"
                data-testid="draft-history-checkpoint"
                onChange={(e) => {
                  const target = checkpoints.find(
                    (c) => c.id === e.target.value,
                  );
                  if (target && page) choose(target, page);
                }}
              >
                {(checkpoints.some((c) => c.id === current.id)
                  ? checkpoints
                  : [current]
                ).map((c) => (
                  <option key={c.id} value={c.id}>
                    {`#${c.sequence} · ${checkpointLabel(c, superseded)}`}
                  </option>
                ))}
              </select>
            </label>
            <SecondaryButton
              size="icon-mobile-sm"
              onClick={next}
              disabled={!hasNext}
              aria-label="Next checkpoint"
              data-testid="draft-history-next"
            >
              <span className="hidden sm:inline">Next</span>
              <ChevronRight className="h-4 w-4" aria-hidden />
            </SecondaryButton>
          </div>
          <p
            className="text-xs text-muted-foreground"
            aria-live="polite"
            data-testid="draft-history-current"
          >
            <span className="font-medium text-foreground">
              {checkpointLabel(current, superseded)}
            </span>
            {' · '}Recorded {formatTime(current.recorded_at)} · Historical
            roster and ratings
          </p>
        </>
      )}
    </section>
  );
}
