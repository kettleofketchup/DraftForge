import { useState } from 'react';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import { Spinner } from '~/components/ui/spinner';
import { toastSeasonError, useUpdateSeasonNotifications } from '../mutations';
import { configHasProblems } from '../notificationRules';
import { allowedTransitions } from '../permissions';
import {
  useSeasonNotificationOptions,
  useSeasonNotifications,
} from '../queries';
import type { NotificationConfig, SeasonDetail } from '../schemas';
import { NotificationsEditor } from './NotificationsEditor';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  season: SeasonDetail;
}

/** Mount it only while open so each opening starts from the stored config. */
export function SeasonNotificationsDialog({
  open,
  onOpenChange,
  season,
}: Props) {
  const options = useSeasonNotificationOptions(season.league_id);
  const stored = useSeasonNotifications(season.pk);
  const save = useUpdateSeasonNotifications(season.pk);
  const [draft, setDraft] = useState<NotificationConfig | null>(null);
  const config = draft ?? stored.data?.config;
  const catalog = options.data?.catalog;
  const finished = allowedTransitions(season.status).length === 0;
  const ready = config !== undefined && catalog !== undefined;

  async function onSubmit() {
    if (!ready || save.isPending) return;
    try {
      await save.mutateAsync(config);
      toast.success('Discord messages saved');
      onOpenChange(false);
    } catch (err) {
      toastSeasonError(err, 'Could not save the Discord messages');
    }
  }

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Discord messages"
      description={
        finished
          ? 'This season has finished, so these can no longer be changed.'
          : season.name
      }
      isSubmitting={save.isPending}
      submitDisabled={!ready || finished || configHasProblems(config, catalog)}
      onSubmit={onSubmit}
      showFooter={!finished}
      size="lg"
      data-testid="season-notifications-dialog"
      submitTestId="season-notifications-save"
    >
      {ready ? (
        <NotificationsEditor
          value={config}
          onChange={setDraft}
          catalog={catalog}
          readOnly={finished}
          scope={{ leagueId: season.league_id, kind: 'season' }}
          discordLinked={options.data?.discord_linked ?? false}
          problems={stored.data?.problems}
        />
      ) : options.isError || stored.isError ? (
        <p className="text-sm text-error" role="alert">
          Could not load the Discord messages.
        </p>
      ) : (
        <div className="flex justify-center py-4">
          <Spinner className="size-5 text-muted-foreground" />
        </div>
      )}
    </FormDialog>
  );
}
