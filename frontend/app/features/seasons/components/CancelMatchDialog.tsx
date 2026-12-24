import { useState } from 'react';
import { toast } from 'sonner';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { Label } from '~/components/ui/label';
import { Textarea } from '~/components/ui/textarea';
import { toastSeasonError, useCancelMatch } from '../mutations';
import {
  CancelRequestSchema,
  type SeasonDetail,
  type SeasonMatchOut,
} from '../schemas';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
  onOpenChange: (open: boolean) => void;
}

/** League admins cancel one regular-season match with a reason. Mount only while open. */
export function CancelMatchDialog({ season, match, onOpenChange }: Props) {
  const cancel = useCancelMatch(season);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);

  const confirm = async () => {
    const parsed = CancelRequestSchema.safeParse({ reason: reason.trim() });
    if (!parsed.success) {
      setError(
        reason.trim() === ''
          ? 'Give a reason for cancelling.'
          : 'The reason is too long (500 characters at most).',
      );
      return;
    }
    setError(null);
    try {
      await cancel.mutateAsync({ match, reason: parsed.data.reason });
      toast.success('Match cancelled');
      onOpenChange(false);
    } catch (err) {
      toastSeasonError(err, 'Could not cancel the match');
    }
  };

  return (
    <ConfirmDialog
      open
      onOpenChange={onOpenChange}
      title="Cancel this match?"
      description={`${match.team_a?.name ?? 'TBD'} vs ${match.team_b?.name ?? 'TBD'} counts for neither team. This cannot be undone.`}
      confirmLabel="Cancel match"
      cancelLabel="Keep match"
      variant="destructive"
      isLoading={cancel.isPending}
      closeOnConfirm={false}
      onConfirm={confirm}
      confirmTestId="season-cancel-confirm"
      contentTestId="season-cancel-dialog"
      bodyContent={
        <div className="flex flex-col gap-2">
          <Label htmlFor="season-cancel-reason">Reason</Label>
          <Textarea
            id="season-cancel-reason"
            rows={3}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
            aria-invalid={!!error}
            data-testid="season-cancel-reason"
          />
          {error && (
            <p className="text-sm text-destructive" role="alert">
              {error}
            </p>
          )}
        </div>
      }
    />
  );
}
