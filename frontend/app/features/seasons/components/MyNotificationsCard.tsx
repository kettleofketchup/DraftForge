import { useId } from 'react';
import { Card } from '~/components/ui/card';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import { toastSeasonError, useSetUpdatesMuted } from '../mutations';
import { useMySeasonNotifications } from '../queries';

/** The viewer's own mute; it covers every season in the organization. */
export function MyNotificationsCard({ seasonId }: { seasonId: number }) {
  const id = useId();
  const { data } = useMySeasonNotifications(seasonId);
  const save = useSetUpdatesMuted(seasonId);
  if (!data?.can_mute) return null;
  const muted = save.isPending ? save.variables : data.updates_muted;

  return (
    <Card
      role="group"
      aria-labelledby={`${id}-title`}
      className="flex flex-col gap-3 p-4"
      data-testid="my-notifications"
    >
      <h3 id={`${id}-title`} className="font-semibold">
        Discord messages from this organization&apos;s seasons
      </h3>
      <div className="flex items-center gap-3">
        <Switch
          id={`${id}-updates`}
          type="button"
          checked={!muted}
          onCheckedChange={(on) =>
            save.mutate(!on, {
              onError: (err) =>
                toastSeasonError(
                  err,
                  'Could not save your Discord message choice',
                ),
            })
          }
          disabled={save.isPending}
          data-testid="my-notifications-toggle"
        />
        <Label htmlFor={`${id}-updates`}>
          Rosters, match time changes and match reminders
        </Label>
      </div>
      {data.always_sent.length > 0 && (
        <p className="text-sm text-muted-foreground">
          Always sent: {data.always_sent.join(', ')}.
        </p>
      )}
    </Card>
  );
}
