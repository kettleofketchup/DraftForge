import { useState } from 'react';
import { toast } from 'sonner';
import { localToUTC, utcToLocalInput } from '~/components/events/schemas';
import { FormDialog } from '~/components/ui/dialogs';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { toastSeasonError, useSetMatchTime } from '../mutations';
import {
  safeTimezone,
  type SeasonDetail,
  type SeasonMatchOut,
} from '../schemas';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
  onOpenChange: (open: boolean) => void;
}

/** Staff set any time for an open match, entered in the season timezone. Mount only while open. */
export function StaffScheduleDialog({ season, match, onOpenChange }: Props) {
  const tz = safeTimezone(season.timezone);
  const setTime = useSetMatchTime(season);
  const [value, setValue] = useState(utcToLocalInput(match.scheduled_at, tz));
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!value) return setError('Pick a date and time.');
    setError(null);
    try {
      await setTime.mutateAsync({
        matchId: match.pk,
        scheduledAt: localToUTC(value, tz),
      });
      toast.success('Match time set');
      onOpenChange(false);
    } catch (err) {
      toastSeasonError(err, 'Could not set the match time');
    }
  };

  return (
    <FormDialog
      open
      onOpenChange={onOpenChange}
      title="Set match time"
      description={`${match.team_a?.name ?? 'TBD'} vs ${match.team_b?.name ?? 'TBD'}. A pending reschedule proposal is dropped.`}
      submitLabel="Set time"
      isSubmitting={setTime.isPending}
      onSubmit={submit}
      size="md"
      data-testid="season-schedule-dialog"
      submitTestId="season-schedule-submit"
    >
      <div className="flex flex-col gap-2">
        <Label htmlFor="season-schedule-at">Match time</Label>
        <Input
          id="season-schedule-at"
          type="datetime-local"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
            setError(null);
          }}
          aria-invalid={!!error}
          data-testid="season-schedule-at"
        />
        <p
          className="text-xs text-muted-foreground"
          data-testid="season-schedule-tz"
        >
          Times are in {tz}.
        </p>
        {error && (
          <p className="text-sm text-destructive" role="alert">
            {error}
          </p>
        )}
      </div>
    </FormDialog>
  );
}
