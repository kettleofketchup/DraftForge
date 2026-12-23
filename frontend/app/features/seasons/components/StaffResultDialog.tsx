import { useState } from 'react';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import { Label } from '~/components/ui/label';
import { ToggleGroup, ToggleGroupItem } from '~/components/ui/toggle-group';
import { toastSeasonError, useEnterResult } from '../mutations';
import type { ResultRequest, SeasonDetail, SeasonMatchOut } from '../schemas';
import { GameRows, initialGameRows, useGameRows } from './GameRows';

type Outcome = 'games' | 'forfeit' | 'double_forfeit';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
  onOpenChange: (open: boolean) => void;
}

/** Rows from the decided games, else the captain's report. */
function startingRows(match: SeasonMatchOut) {
  if (match.games.length > 0)
    return initialGameRows(
      match.best_of,
      match.games.map((g) => ({
        winner: g.winner_id,
        steam: g.steam_match_id,
      })),
    );
  return initialGameRows(
    match.best_of,
    match.reported_games?.map((g) => ({
      winner: g.winner_team_id,
      steam: g.steam_match_id,
    })),
  );
}

export function isCorrection(match: Pick<SeasonMatchOut, 'status'>): boolean {
  return match.status === 'completed' || match.status === 'forfeit';
}

/**
 * Staff enter a result directly; on a decided match (admins only) it is a
 * correction. Forfeits exist only in the regular season. Mount only while open.
 */
export function StaffResultDialog({ season, match, onOpenChange }: Props) {
  const enter = useEnterResult(season);
  const { rows, setRows, result } = useGameRows(match, startingRows(match));
  const regular = match.stage === 'regular';
  const [outcome, setOutcome] = useState<Outcome>(
    regular && match.double_forfeit
      ? 'double_forfeit'
      : regular && match.forfeit_by_id !== null
        ? 'forfeit'
        : 'games',
  );
  const [forfeitBy, setForfeitBy] = useState<number | null>(
    match.forfeit_by_id,
  );
  const [error, setError] = useState<string | null>(null);
  const correction = isCorrection(match);

  const body = (): ResultRequest | string => {
    if (outcome === 'double_forfeit')
      return { forfeit_by: null, double_forfeit: true };
    if (outcome === 'forfeit')
      return forfeitBy === null
        ? 'Pick the team that forfeits.'
        : { forfeit_by: forfeitBy, double_forfeit: false };
    if (!result.ok) return result.error;
    return { games: result.games, forfeit_by: null, double_forfeit: false };
  };

  const submit = async () => {
    const request = body();
    if (typeof request === 'string') return setError(request);
    setError(null);
    try {
      await enter.mutateAsync({ match, body: request });
      toast.success(correction ? 'Result corrected' : 'Result saved');
      onOpenChange(false);
    } catch (err) {
      toastSeasonError(err, 'Could not save the result');
    }
  };

  const teams = [match.team_a, match.team_b].filter((t) => t !== null);

  return (
    <FormDialog
      open
      onOpenChange={onOpenChange}
      title={correction ? 'Correct result' : 'Set result'}
      description={`${match.team_a?.name ?? 'TBD'} vs ${match.team_b?.name ?? 'TBD'} · best of ${match.best_of}`}
      submitLabel={correction ? 'Save correction' : 'Save result'}
      isSubmitting={enter.isPending}
      onSubmit={submit}
      size="lg"
      data-testid="season-staff-result-dialog"
      submitTestId="season-staff-result-submit"
    >
      <div className="flex flex-col gap-4">
        {regular && (
          <ToggleGroup
            type="single"
            variant="outline"
            value={outcome}
            onValueChange={(v) => {
              if (v) setOutcome(v as Outcome);
              setError(null);
            }}
            aria-label="Outcome"
            className="flex-wrap"
            data-testid="season-staff-result-outcome"
          >
            <ToggleGroupItem
              value="games"
              data-testid="season-staff-result-outcome-games"
            >
              Games
            </ToggleGroupItem>
            <ToggleGroupItem
              value="forfeit"
              data-testid="season-staff-result-outcome-forfeit"
            >
              Forfeit
            </ToggleGroupItem>
            <ToggleGroupItem
              value="double_forfeit"
              data-testid="season-staff-result-outcome-double"
            >
              Double forfeit
            </ToggleGroupItem>
          </ToggleGroup>
        )}
        {outcome === 'games' && (
          <GameRows
            match={match}
            rows={rows}
            onChange={(next) => {
              setRows(next);
              setError(null);
            }}
            testIdPrefix="season-staff-result"
          />
        )}
        {outcome === 'forfeit' && (
          <div className="flex flex-col gap-2">
            <Label>Team that forfeits</Label>
            <ToggleGroup
              type="single"
              variant="outline"
              value={forfeitBy === null ? '' : String(forfeitBy)}
              onValueChange={(v) => setForfeitBy(v ? Number(v) : null)}
              aria-label="Team that forfeits"
              className="flex-wrap"
            >
              {teams.map((t, side) => (
                <ToggleGroupItem
                  key={t.pk}
                  value={String(t.pk)}
                  data-testid={`season-staff-result-forfeit-${side === 0 ? 'a' : 'b'}`}
                >
                  {t.name}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>
        )}
        {outcome === 'double_forfeit' && (
          <p className="text-sm text-muted-foreground">
            Both teams lose the match and score no games.
          </p>
        )}
        {error && (
          <p
            className="text-sm text-destructive"
            role="alert"
            data-testid="season-staff-result-error"
          >
            {error}
          </p>
        )}
      </div>
    </FormDialog>
  );
}
