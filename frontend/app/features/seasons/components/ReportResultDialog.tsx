import { useState } from 'react';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import { toastSeasonError, useReportMatch } from '../mutations';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import { GameRows, useGameRows } from './GameRows';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
  onOpenChange: (open: boolean) => void;
}

/** A captain reports the games; the opponent and staff then review it. Mount only while open. */
export function ReportResultDialog({ season, match, onOpenChange }: Props) {
  const report = useReportMatch(season);
  const { rows, setRows, result } = useGameRows(match);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!result.ok) return setError(result.error);
    setError(null);
    try {
      await report.mutateAsync({ match, games: result.games });
      toast.success('Result reported; staff will confirm it.');
      onOpenChange(false);
    } catch (err) {
      toastSeasonError(err, 'Could not report the result');
    }
  };

  return (
    <FormDialog
      open
      onOpenChange={onOpenChange}
      title="Report result"
      description={`${match.team_a?.name ?? 'TBD'} vs ${match.team_b?.name ?? 'TBD'} · best of ${match.best_of}`}
      submitLabel="Report"
      isSubmitting={report.isPending}
      onSubmit={submit}
      size="lg"
      data-testid="season-report-dialog"
      submitTestId="season-report-submit"
    >
      <GameRows
        match={match}
        rows={rows}
        onChange={(next) => {
          setRows(next);
          setError(null);
        }}
        testIdPrefix="season-report"
      />
      {error && (
        <p
          className="text-sm text-destructive"
          role="alert"
          data-testid="season-report-error"
        >
          {error}
        </p>
      )}
    </FormDialog>
  );
}
