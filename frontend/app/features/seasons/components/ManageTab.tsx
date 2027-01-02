import { useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { Spinner } from '~/components/ui/spinner';
import { useSeasonTeams } from '../queries';
import type { SeasonDetail } from '../schemas';
import { ApprovalsSection } from './ApprovalsSection';
import { DivisionsSection } from './DivisionsSection';
import { GenerateRoundButton } from './GenerateRoundButton';
import { LifecycleBar } from './LifecycleBar';
import { SaveAsTemplateDialog } from './SaveAsTemplateDialog';
import { SeasonFormDialog } from './SeasonFormDialog';
import { SeasonNotificationsDialog } from './SeasonNotificationsDialog';

interface Props {
  season: SeasonDetail;
}

/** League admins' controls for one season. */
export function ManageTab({ season }: Props) {
  const [editing, setEditing] = useState(false);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [editingMessages, setEditingMessages] = useState(false);
  const { data: teams, isLoading, isError } = useSeasonTeams(season.pk);
  return (
    <div className="flex flex-col gap-6" data-testid="season-manage">
      <LifecycleBar season={season} />
      <GenerateRoundButton season={season} />
      <div className="flex flex-wrap gap-2">
        <SecondaryButton
          size="sm"
          onClick={() => setEditing(true)}
          data-testid="season-edit"
        >
          Edit season
        </SecondaryButton>
        <SecondaryButton
          size="sm"
          onClick={() => setSavingTemplate(true)}
          data-testid="season-save-as-template"
        >
          Save as template
        </SecondaryButton>
        <SecondaryButton
          size="sm"
          onClick={() => setEditingMessages(true)}
          data-testid="season-notifications-open"
        >
          Discord messages
        </SecondaryButton>
      </div>
      {isLoading ? (
        <div className="flex justify-center py-4">
          <Spinner className="size-5 text-muted-foreground" />
        </div>
      ) : isError || !teams ? (
        <p className="text-sm text-error" role="alert">
          Could not load the teams.
        </p>
      ) : (
        <>
          <ApprovalsSection season={season} teams={teams} />
          <DivisionsSection season={season} teams={teams} />
        </>
      )}
      {savingTemplate && (
        <SaveAsTemplateDialog
          open
          onOpenChange={setSavingTemplate}
          season={season}
        />
      )}
      {editingMessages && (
        <SeasonNotificationsDialog
          open
          onOpenChange={setEditingMessages}
          season={season}
        />
      )}
      {editing && (
        <SeasonFormDialog
          open={editing}
          onOpenChange={setEditing}
          mode={{ kind: 'edit', season }}
        />
      )}
    </div>
  );
}
