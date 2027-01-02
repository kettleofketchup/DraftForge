import { useState } from 'react';
import { toast } from 'sonner';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { Label } from '~/components/ui/label';
import { Textarea } from '~/components/ui/textarea';
import { toastSeasonError, useRespondReport } from '../mutations';
import {
  ReportResponseRequestSchema,
  type SeasonDetail,
  type SeasonMatchOut,
} from '../schemas';
import { reportedScore } from './GameRows';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
}

/** The opponent captain acknowledges or disputes a reported score. */
export function ReportResponseActions({ season, match }: Props) {
  const respond = useRespondReport(season);
  const [disputing, setDisputing] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  if (!match.viewer.can_respond) return null;

  const send = async (agree: boolean, why = '') => {
    try {
      await respond.mutateAsync({ match, agree, reason: why });
      toast.success(agree ? 'Report acknowledged' : 'Report disputed');
      setDisputing(false);
    } catch (err) {
      toastSeasonError(err, 'Could not answer the report');
    }
  };

  const dispute = async () => {
    const trimmed = reason.trim();
    const parsed = ReportResponseRequestSchema.safeParse({
      agree: false,
      reason: trimmed,
    });
    if (!trimmed) return setError('Say why you dispute the report.');
    if (!parsed.success)
      return setError('The reason is too long (500 characters at most).');
    setError(null);
    await send(false, trimmed);
  };

  return (
    <div
      className="flex w-full flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center"
      data-testid={`season-match-response-${match.pk}`}
    >
      <span className="text-sm text-muted-foreground">
        Reported: {reportedScore(match)}
      </span>
      <PrimaryButton
        type="button"
        size="sm"
        disabled={respond.isPending}
        onClick={() => send(true)}
        data-testid={`season-match-acknowledge-${match.pk}`}
      >
        Acknowledge
      </PrimaryButton>
      <SecondaryButton
        type="button"
        size="sm"
        disabled={respond.isPending}
        onClick={() => {
          setReason('');
          setError(null);
          setDisputing(true);
        }}
        data-testid={`season-match-dispute-${match.pk}`}
      >
        Dispute
      </SecondaryButton>
      {disputing && (
        <ConfirmDialog
          open
          onOpenChange={setDisputing}
          title="Dispute this report?"
          description="Staff see your reason before they confirm or reject the report."
          confirmLabel="Dispute"
          variant="warning"
          isLoading={respond.isPending}
          closeOnConfirm={false}
          onConfirm={dispute}
          confirmTestId="season-dispute-confirm"
          contentTestId="season-dispute-dialog"
          bodyContent={
            <div className="flex flex-col gap-2">
              <Label htmlFor="season-dispute-reason">Reason</Label>
              <Textarea
                id="season-dispute-reason"
                rows={3}
                value={reason}
                onChange={(e) => {
                  setReason(e.target.value);
                  setError(null);
                }}
                aria-invalid={!!error}
                data-testid="season-dispute-reason"
              />
              {error && (
                <p className="text-sm text-destructive" role="alert">
                  {error}
                </p>
              )}
            </div>
          }
        />
      )}
    </div>
  );
}
