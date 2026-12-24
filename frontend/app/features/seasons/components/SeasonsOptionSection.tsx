import { toast } from 'sonner';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import { toastSeasonError, useUpdateSeasonSettings } from '../mutations';
import { useSeasonSettings } from '../queries';

interface Props {
  leagueId: number;
  /** League payload value, used until the settings load. */
  initialEnabled: boolean;
  /** Refreshes the league page, whose league is not a query. */
  onUpdate?: () => void;
}

/**
 * The Edit League "Enable seasons" switch. It renders inside FormDialog's form,
 * so it has no form of its own and saves through its own PUT.
 */
export function SeasonsOptionSection({
  leagueId,
  initialEnabled,
  onUpdate,
}: Props) {
  const { data } = useSeasonSettings(leagueId);
  const update = useUpdateSeasonSettings(leagueId);
  const enabled = data?.enabled ?? initialEnabled;

  const toggle = async (next: boolean) => {
    try {
      await update.mutateAsync(next);
      toast.success(next ? 'Seasons enabled' : 'Seasons disabled');
      onUpdate?.();
    } catch (err) {
      toastSeasonError(err, 'Could not change the seasons setting');
    }
  };

  return (
    <div
      className="mt-4 border-t border-border/60 pt-4"
      data-testid="league-seasons-option"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <Label htmlFor="league-seasons-enabled">Enable seasons</Label>
          <p className="text-xs text-muted-foreground">
            Adds a Seasons tab where teams register for long team competitions
            with a schedule, standings and playoffs.
          </p>
        </div>
        <Switch
          id="league-seasons-enabled"
          type="button"
          checked={enabled}
          disabled={update.isPending}
          onCheckedChange={toggle}
          data-testid="league-seasons-enabled"
        />
      </div>
    </div>
  );
}
