import { useState } from 'react';
import { toast } from 'sonner';
import { localToUTC, utcToLocalInput } from '~/components/events/schemas';
import { FormDialog } from '~/components/ui/dialogs';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { formatDateTime } from '../format';
import { toastSeasonError, useProposeReschedule } from '../mutations';
import {
  safeTimezone,
  toDate,
  type SeasonDetail,
  type SeasonMatchOut,
} from '../schemas';

const DAY_MS = 24 * 60 * 60 * 1000;

export interface RescheduleWindow {
  from: string;
  to: string;
}

/** The server's window: the default weekly slot plus or minus `reschedule_window_days`. */
export function rescheduleWindow(
  match: Pick<SeasonMatchOut, 'default_slot_at'>,
  windowDays: number,
): RescheduleWindow | null {
  const slot = toDate(match.default_slot_at);
  if (!slot) return null;
  return {
    from: new Date(slot.getTime() - windowDays * DAY_MS).toISOString(),
    to: new Date(slot.getTime() + windowDays * DAY_MS).toISOString(),
  };
}

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
  onOpenChange: (open: boolean) => void;
}

/** A captain proposes a new time inside the window; the other captain accepts. Mount only while open. */
export function RescheduleDialog({ season, match, onOpenChange }: Props) {
  const tz = safeTimezone(season.timezone);
  const propose = useProposeReschedule(season);
  const allowed = rescheduleWindow(match, season.reschedule_window_days);
  const [value, setValue] = useState(utcToLocalInput(match.scheduled_at, tz));
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!value) return setError('Pick a date and time.');
    setError(null);
    try {
      await propose.mutateAsync({
        matchId: match.pk,
        proposedAt: localToUTC(value, tz),
      });
      toast.success('New time proposed; the other captain must accept it.');
      onOpenChange(false);
    } catch (err) {
      toastSeasonError(err, 'Could not propose the new time');
    }
  };

  return (
    <FormDialog
      open
      onOpenChange={onOpenChange}
      title="Propose new time"
      description={`${match.team_a?.name ?? 'TBD'} vs ${match.team_b?.name ?? 'TBD'}`}
      submitLabel="Propose"
      isSubmitting={propose.isPending}
      onSubmit={submit}
      size="md"
      data-testid="season-reschedule-dialog"
      submitTestId="season-reschedule-submit"
    >
      <div className="flex flex-col gap-2">
        <Label htmlFor="season-reschedule-at">New time</Label>
        <Input
          id="season-reschedule-at"
          type="datetime-local"
          value={value}
          min={allowed ? utcToLocalInput(allowed.from, tz) : undefined}
          max={allowed ? utcToLocalInput(allowed.to, tz) : undefined}
          onChange={(e) => {
            setValue(e.target.value);
            setError(null);
          }}
          aria-invalid={!!error}
          data-testid="season-reschedule-at"
        />
        <p
          className="text-xs text-muted-foreground"
          data-testid="season-reschedule-window"
        >
          {allowed
            ? `Allowed between ${formatDateTime(allowed.from, tz)} and ${formatDateTime(allowed.to, tz)}, at least an hour from now. Times are in ${tz}.`
            : `Times are in ${tz}.`}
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
