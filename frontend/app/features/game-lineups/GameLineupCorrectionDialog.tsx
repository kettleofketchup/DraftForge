import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import type { TeamType } from '~/components/tournament/types';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import { Textarea } from '~/components/ui/textarea';
import { DisplayName } from '~/components/user/avatar';
import { getLogger } from '~/lib/logger';
import { lineupError } from './api';
import {
  invalidateLineup,
  useCorrectLineup,
  useGameLineupHistory,
} from './queries';

const log = getLogger('game-lineups:correction');

const REASON_MAX_LENGTH = 500;

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  gameId: number;
  tournamentId: number | null | undefined;
  teams: TeamType[];
  radiantTeamId: number | null | undefined;
  direTeamId: number | null | undefined;
  onCorrected: () => void;
}

function teamLabel(team: TeamType): string {
  if (team.name) return team.name;
  return team.captain
    ? `${DisplayName(team.captain)}'s Team`
    : `Team ${team.pk}`;
}

/** Staff correction: re-records both sides from their current teams with a reason. */
export function GameLineupCorrectionDialog({
  open,
  onOpenChange,
  gameId,
  tournamentId,
  teams,
  radiantTeamId,
  direTeamId,
  onCorrected,
}: Props) {
  const client = useQueryClient();
  const correct = useCorrectLineup(gameId, tournamentId);
  // staleTime 0 forces a refetch on every open, so a cached history page
  // never supplies the expected version.
  const current = useGameLineupHistory(gameId, null, open, true);
  const expectedVersion = current.data?.active_version ?? 0;
  const versionReady =
    current.isSuccess && !current.isFetching && current.data != null;
  const [radiant, setRadiant] = useState<number | null>(radiantTeamId ?? null);
  const [dire, setDire] = useState<number | null>(direTeamId ?? null);
  const [reason, setReason] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setRadiant(radiantTeamId ?? null);
    setDire(direTeamId ?? null);
    setReason('');
    setConfirmed(false);
    setError(null);
  }, [open, radiantTeamId, direTeamId]);

  const options = teams.filter(
    (t): t is TeamType & { pk: number } => t.pk != null,
  );
  const valid =
    versionReady &&
    reason.trim().length > 0 &&
    confirmed &&
    radiant != null &&
    dire != null &&
    radiant !== dire;

  const handleSubmit = () => {
    if (!valid || correct.isPending) return;
    setError(null);
    correct.mutate(
      {
        expected_version: expectedVersion,
        reason: reason.trim(),
        radiant_team_id: radiant,
        dire_team_id: dire,
      },
      {
        onSuccess: (response) => {
          log.info('game_lineup_corrected', {
            gameId,
            version: response.lineup.version,
          });
          onCorrected();
          onOpenChange(false);
        },
        onError: (err) => {
          const detail = lineupError(err);
          log.warn('game_lineup_correction_rejected', {
            gameId,
            code: detail.code,
            status: detail.status,
          });
          if (detail.code === 'stale_lineup_version' || detail.status === 409) {
            invalidateLineup(client, gameId, tournamentId);
          }
          setError(
            detail.code === 'stale_lineup_version'
              ? 'This lineup changed since you opened it. The current version has been reloaded; review it and submit again.'
              : detail.message,
          );
        },
      },
    );
  };

  const sidePicker = (
    label: string,
    value: number | null,
    onChange: (v: number) => void,
    testId: string,
  ) => (
    <label className="flex flex-col gap-1 text-sm">
      {label}
      <BrandSelect
        value={value == null ? undefined : String(value)}
        disabled={correct.isPending}
        onValueChange={(v) => onChange(Number(v))}
      >
        <BrandSelectTrigger className="min-h-11 w-full" data-testid={testId}>
          <SelectValue placeholder="Choose a team" />
        </BrandSelectTrigger>
        <BrandSelectContent>
          {options.map((team) => (
            <BrandSelectItem
              key={team.pk}
              value={String(team.pk)}
              data-testid={`lineup-correction-team-${team.pk}`}
            >
              {teamLabel(team)}
            </BrandSelectItem>
          ))}
        </BrandSelectContent>
      </BrandSelect>
    </label>
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="lineup-correction-dialog">
        <DialogHeader>
          <DialogTitle>Correct recorded lineup</DialogTitle>
          <DialogDescription>
            Records a new lineup version from each side&apos;s current roster.
            Earlier versions stay in the history.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          {sidePicker(
            'Team 1',
            radiant,
            setRadiant,
            'lineup-correction-radiant',
          )}
          {sidePicker('Team 2', dire, setDire, 'lineup-correction-dire')}
          {radiant != null && radiant === dire && (
            <p className="text-sm text-destructive">
              Choose two different teams.
            </p>
          )}
          <label className="flex flex-col gap-1 text-sm">
            Reason
            <Textarea
              value={reason}
              maxLength={REASON_MAX_LENGTH}
              disabled={correct.isPending}
              onChange={(e) => setReason(e.target.value)}
              placeholder="What was wrong with the recorded lineup?"
              data-testid="lineup-correction-reason"
            />
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={correct.isPending}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-border accent-primary"
              data-testid="lineup-correction-confirm"
            />
            I understand this replaces the lineup shown for this game and is
            kept in its audit history.
          </label>
          {error && (
            <p
              role="alert"
              className="text-sm text-destructive"
              data-testid="lineup-correction-error"
            >
              {error}
            </p>
          )}
        </div>
        <DialogFooter>
          <SecondaryButton
            onClick={() => onOpenChange(false)}
            disabled={correct.isPending}
          >
            Cancel
          </SecondaryButton>
          <PrimaryButton
            onClick={handleSubmit}
            disabled={!valid || correct.isPending}
            data-testid="lineup-correction-submit"
          >
            {correct.isPending ? 'Saving…' : 'Record correction'}
          </PrimaryButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
