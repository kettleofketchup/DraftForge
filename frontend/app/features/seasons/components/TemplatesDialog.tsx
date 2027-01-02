import { Plus } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { Card } from '~/components/ui/card';
import { DeleteDialog, InfoDialog } from '~/components/ui/dialogs';
import { Spinner } from '~/components/ui/spinner';
import { templateSummary } from '../format';
import { toastSeasonError, useTemplateMutations } from '../mutations';
import { messagesSummary } from '../notificationRules';
import { useSeasonTemplates } from '../queries';
import type { SeasonTemplateOut } from '../schemas';
import { SeasonStatusBadge } from './SeasonStatusBadge';
import { TemplateFormDialog } from './TemplateFormDialog';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  leagueId: number;
  leagueTimezone: string;
}

type Editing = { kind: 'new' } | { kind: 'edit'; template: SeasonTemplateOut };

/** League admins' list of season templates. */
export function TemplatesDialog({
  open,
  onOpenChange,
  leagueId,
  leagueTimezone,
}: Props) {
  const { data: templates, isLoading, isError } = useSeasonTemplates(leagueId);
  const { remove } = useTemplateMutations(leagueId);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [deleting, setDeleting] = useState<SeasonTemplateOut | null>(null);

  async function onDelete(template: SeasonTemplateOut) {
    try {
      await remove.mutateAsync(template.pk);
      toast.success('Template deleted');
    } catch (err) {
      toastSeasonError(err, 'Could not delete the template');
    }
  }

  return (
    <>
      <InfoDialog
        open={open}
        onOpenChange={onOpenChange}
        title="Season templates"
        description="Saved rules to start new seasons from. Changing a template never changes existing seasons."
        size="lg"
        data-testid="season-templates-dialog"
      >
        <div className="flex flex-col gap-3">
          <PrimaryButton
            size="sm"
            type="button"
            className="self-end"
            onClick={() => setEditing({ kind: 'new' })}
            data-testid="template-new"
          >
            <Plus aria-hidden />
            New template
          </PrimaryButton>
          {isLoading ? (
            <div className="flex justify-center py-4">
              <Spinner className="size-5 text-muted-foreground" />
            </div>
          ) : isError || !templates ? (
            <p className="text-sm text-error" role="alert">
              Could not load the templates.
            </p>
          ) : templates.length === 0 ? (
            <p className="py-4 text-center text-muted-foreground">
              No templates yet.
            </p>
          ) : (
            templates.map((t) => (
              <Card
                key={t.pk}
                className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                data-testid={`template-row-${t.pk}`}
              >
                <div className="flex min-w-0 flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold wrap-anywhere">
                      {t.name}
                    </span>
                    {t.is_default && (
                      <SeasonStatusBadge
                        kind="role"
                        status="default_template"
                      />
                    )}
                  </div>
                  <span className="text-sm text-muted-foreground">
                    {templateSummary(t)}
                  </span>
                  <span className="text-sm text-muted-foreground">
                    Discord messages {messagesSummary(t.notifications)}
                  </span>
                </div>
                <div className="flex gap-2">
                  <SecondaryButton
                    size="sm"
                    type="button"
                    aria-label={`Edit ${t.name}`}
                    onClick={() => setEditing({ kind: 'edit', template: t })}
                    data-testid={`template-edit-${t.pk}`}
                  >
                    Edit
                  </SecondaryButton>
                  <SecondaryButton
                    size="sm"
                    type="button"
                    aria-label={`Delete ${t.name}`}
                    onClick={() => setDeleting(t)}
                    data-testid={`template-delete-${t.pk}`}
                  >
                    Delete
                  </SecondaryButton>
                </div>
              </Card>
            ))
          )}
        </div>
      </InfoDialog>
      {editing && (
        <TemplateFormDialog
          open
          onOpenChange={(o) => {
            if (!o) setEditing(null);
          }}
          leagueId={leagueId}
          leagueTimezone={leagueTimezone}
          template={editing.kind === 'edit' ? editing.template : undefined}
        />
      )}
      {deleting && (
        <DeleteDialog
          open
          onOpenChange={(o) => {
            if (!o) setDeleting(null);
          }}
          entityKind="template"
          entityName={deleting.name}
          description="Seasons already created from it keep their settings."
          isLoading={remove.isPending}
          onConfirm={() => onDelete(deleting)}
          inputTestId="template-delete-name"
          confirmTestId="template-delete-confirm"
        />
      )}
    </>
  );
}
