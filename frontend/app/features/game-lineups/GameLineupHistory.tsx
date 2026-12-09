import { History, Lock, PencilLine } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';
import type { BracketMatch } from '~/components/bracket/types';
import type { TeamType } from '~/components/tournament/types';
import { Badge } from '~/components/ui/badge';
import { Button } from '~/components/ui/button';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { DisplayName } from '~/components/user/avatar';
import type { TeamStatePeople } from '~/features/team-states/schemas';
import { getLogger } from '~/lib/logger';
import { cn } from '~/lib/utils';
import { useBracketStore } from '~/store/bracketStore';
import { useUserStore } from '~/store/userStore';
import { lineupError } from './api';
import { GameLineupCorrectionDialog } from './GameLineupCorrectionDialog';
import { useGameLineupHistory, useLockLineup } from './queries';
import {
  LINEUP_KIND_LABELS,
  lineupStatus,
  UNKNOWN_LINEUP_HINT,
  type LineupView,
} from './selection';

const log = getLogger('game-lineups:panel');

function formatRecordedAt(value: string): string {
  return new Date(value).toLocaleString();
}

function actorLabel(actorId: number, people: TeamStatePeople): string {
  const person = people[String(actorId)];
  return person?.available ? DisplayName(person) : `Player #${actorId}`;
}

interface HistoryProps {
  gameId: number;
  selectedRevisionId: string | null;
  onSelect: (revisionId: string | null) => void;
}

/** Newest-first lineup versions, paged with the server's opaque cursor. */
export function GameLineupHistory({
  gameId,
  selectedRevisionId,
  onSelect,
}: HistoryProps) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const { data, isPending, isError } = useGameLineupHistory(gameId, cursor);

  if (isPending) {
    return (
      <p className="text-sm text-muted-foreground">Loading lineup history…</p>
    );
  }
  if (isError || data == null) {
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid="lineup-history-unavailable"
      >
        Lineup history is not available to you.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-2" data-testid="lineup-history">
      {data.revisions.length === 0 && (
        <p className="text-sm text-muted-foreground">No recorded versions.</p>
      )}
      <ul className="flex flex-col gap-2 p-1">
        {data.revisions.map((revision) => {
          const isActive = revision.id === data.active_revision_id;
          const isSelected =
            revision.id === selectedRevisionId ||
            (selectedRevisionId == null && isActive);
          return (
            <li key={revision.id}>
              <Button
                variant="ghost"
                size="content"
                touch
                onClick={() => onSelect(revision.id)}
                aria-current={isSelected ? 'true' : undefined}
                data-testid={`lineup-version-${revision.id}`}
                className={cn(
                  'w-full flex-col items-start gap-0.5 border px-3 text-left font-normal',
                  isSelected ? 'border-primary bg-primary/10' : 'border-border',
                )}
              >
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">v{revision.version}</span>
                  <span>{LINEUP_KIND_LABELS[revision.kind]}</span>
                  {isActive && <Badge variant="outline">Active</Badge>}
                </span>
                <span className="text-xs text-muted-foreground">
                  {formatRecordedAt(revision.recorded_at)}
                </span>
                {revision.actor_id != null ? (
                  <span
                    className="text-xs text-muted-foreground"
                    data-testid="lineup-version-actor"
                  >
                    By {actorLabel(revision.actor_id, data.people)}
                  </span>
                ) : null}
                {revision.reason ? (
                  <span className="text-xs text-muted-foreground">
                    Reason: {revision.reason}
                  </span>
                ) : null}
              </Button>
            </li>
          );
        })}
      </ul>
      <div className="flex gap-2">
        {cursors.length > 1 && (
          <SecondaryButton
            size="sm"
            onClick={() => setCursors((c) => c.slice(0, -1))}
            data-testid="lineup-history-newer"
          >
            Newer versions
          </SecondaryButton>
        )}
        {data.next_cursor && (
          <SecondaryButton
            size="sm"
            onClick={() => setCursors((c) => [...c, data.next_cursor])}
            data-testid="lineup-history-older"
          >
            Older versions
          </SecondaryButton>
        )}
      </div>
    </div>
  );
}

interface PanelProps {
  match: BracketMatch;
  canManage: boolean;
  embedded?: boolean;
  selectedRevisionId: string | null;
  onSelect: (revisionId: string | null) => void;
  teams: TeamType[];
  view?: LineupView;
}

/** Lineup status, version history and staff lock/correction for one game. */
export function GameLineupPanel({
  match,
  canManage,
  embedded = false,
  selectedRevisionId,
  onSelect,
  teams,
  view,
}: PanelProps) {
  const tournamentId = useUserStore((s) => s.tournament?.pk ?? null);
  const bracketDirty = useBracketStore((s) => s.isDirty);
  const [showHistory, setShowHistory] = useState(selectedRevisionId != null);
  const [showCorrection, setShowCorrection] = useState(false);
  const gameId = match.gameId;
  const lock = useLockLineup(gameId ?? 0, tournamentId);
  const status = lineupStatus(
    match.lineup,
    !!match.radiantTeam && !!match.direTeam,
  );
  const staff = canManage && !embedded && gameId != null;
  const version = match.lineup?.version ?? 0;
  const liveRadiant = match.liveTeamIds?.radiant ?? match.radiantTeam?.pk;
  const liveDire = match.liveTeamIds?.dire ?? match.direTeam?.pk;
  const canCorrect =
    staff &&
    liveRadiant != null &&
    liveDire != null &&
    (status.key === 'locked' || status.key === 'unknown');
  const selected =
    view?.mode === 'pinned' && !view.isActive ? view.revision : null;
  const showSelectionBanner =
    selectedRevisionId != null && !(view?.mode === 'pinned' && view.isActive);

  const handleLock = () => {
    if (gameId == null) return;
    lock.mutate(version, {
      onSuccess: () => {
        onSelect(null);
        toast.success('Lineup locked');
      },
      onError: (err) => {
        const detail = lineupError(err);
        log.warn('game_lineup_lock_rejected', { gameId, code: detail.code });
        toast.error(
          detail.code === 'stale_lineup_version'
            ? 'This lineup changed; the current version has been reloaded.'
            : detail.message,
        );
      },
    });
  };

  return (
    <div
      className="border-t pt-4 flex flex-col gap-3"
      data-testid="lineup-panel"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge
          variant="outline"
          data-testid="lineup-status"
          data-lineup-status={status.key}
        >
          {status.label}
        </Badge>
        {status.key === 'unknown' && (
          <span className="text-xs text-muted-foreground">
            {UNKNOWN_LINEUP_HINT}
          </span>
        )}
      </div>

      {showSelectionBanner && (
        <div
          role="status"
          className="flex flex-wrap items-center gap-2 rounded bg-warning/10 px-3 py-2 text-sm text-warning"
          data-testid="lineup-selected-banner"
        >
          <span>
            {selected
              ? `Viewing lineup v${selected.version} · ${LINEUP_KIND_LABELS[selected.kind]} · ${formatRecordedAt(selected.recorded_at)}`
              : 'Viewing a selected lineup version.'}
          </span>
          <SecondaryButton
            size="sm"
            onClick={() => onSelect(null)}
            data-testid="lineup-return-active"
          >
            View active lineup
          </SecondaryButton>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {staff && status.key === 'preview' && (
          <PrimaryButton
            size="sm"
            onClick={handleLock}
            disabled={lock.isPending || bracketDirty}
            title={
              bracketDirty
                ? 'Save or discard bracket edits before locking the lineup'
                : undefined
            }
            data-testid="lineup-lock-btn"
          >
            <Lock className="size-4 mr-1" />
            Lock lineup
          </PrimaryButton>
        )}
        {canCorrect && (
          <SecondaryButton
            size="sm"
            onClick={() => setShowCorrection(true)}
            disabled={bracketDirty}
            title={
              bracketDirty
                ? 'Save or discard bracket edits before correcting the lineup'
                : undefined
            }
            data-testid="lineup-correct-btn"
          >
            <PencilLine className="size-4 mr-1" />
            Correct lineup
          </SecondaryButton>
        )}
        {gameId != null && (
          <SecondaryButton
            size="sm"
            onClick={() => setShowHistory((v) => !v)}
            aria-expanded={showHistory}
            data-testid="lineup-history-toggle"
          >
            <History className="size-4 mr-1" />
            Lineup history
          </SecondaryButton>
        )}
      </div>

      {showHistory && gameId != null && (
        <GameLineupHistory
          key={gameId}
          gameId={gameId}
          selectedRevisionId={selectedRevisionId}
          onSelect={onSelect}
        />
      )}

      {canCorrect && gameId != null && (
        <GameLineupCorrectionDialog
          open={showCorrection}
          onOpenChange={setShowCorrection}
          gameId={gameId}
          tournamentId={tournamentId}
          teams={teams}
          radiantTeamId={liveRadiant}
          direTeamId={liveDire}
          onCorrected={() => {
            onSelect(null);
            toast.success('Lineup correction recorded');
          }}
        />
      )}
    </div>
  );
}
