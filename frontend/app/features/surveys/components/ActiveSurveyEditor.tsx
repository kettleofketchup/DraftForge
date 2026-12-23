import { useState } from 'react';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import type { SurveyAccess } from '../access';
import {
  QuestionnaireBodySchema,
  type SurveyInstanceResult,
} from '../api.generated';
import {
  useCloseSurvey,
  usePublishActiveSurvey,
  useSetSurveyInvitations,
} from '../managementQueries';
import { QuestionnaireEditor } from './QuestionnaireEditor';
export function ActiveSurveyEditor({
  survey,
  access,
}: {
  survey: SurveyInstanceResult;
  access: SurveyAccess;
}) {
  if (!access.canManage) return null;
  return (
    <Editor
      key={`${access.viewerPk}:${survey.id}:${survey.revision_id}`}
      survey={survey}
      access={access}
    />
  );
}
function Editor({
  survey,
  access,
}: {
  survey: SurveyInstanceResult;
  access: SurveyAccess;
}) {
  const publish = usePublishActiveSurvey(survey.id, access);
  const close = useCloseSurvey(survey.id, access);
  const invitations = useSetSurveyInvitations(survey.id, access);
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState(survey.questionnaire);
  const [confirm, setConfirm] = useState<
    'close' | 'disable' | 'publish' | null
  >(null);
  const [error, setError] = useState('');
  const busy = publish.isPending || close.isPending || invitations.isPending;
  return (
    <div className="flex flex-col gap-3" data-testid="survey-active-editor">
      <p className="text-sm text-muted-foreground">
        Active revisions change this event only. Existing responses retain their
        original revision. Draft answers may need review.
      </p>
      <div className="flex flex-wrap gap-2">
        <SecondaryButton
          type="button"
          disabled={busy || survey.state === 'closed'}
          onClick={() => setEditing(!editing)}
        >
          Edit active revision
        </SecondaryButton>
        <SecondaryButton
          type="button"
          disabled={busy || survey.state === 'closed'}
          onClick={async () => {
            if (survey.future_invitations) setConfirm('disable');
            else {
              try {
                await invitations.mutateAsync(true);
              } catch {
                setError(
                  'Invitation setting was not saved. Refresh and retry.',
                );
              }
            }
          }}
        >
          {survey.future_invitations
            ? 'Disable future invitations'
            : 'Enable future invitations'}
        </SecondaryButton>
        <SecondaryButton
          type="button"
          disabled={busy || survey.state === 'closed'}
          onClick={() => setConfirm('close')}
        >
          Close survey
        </SecondaryButton>
      </div>
      {editing && (
        <>
          <QuestionnaireEditor value={body} onChange={setBody} />
          <PrimaryButton
            type="button"
            className="self-start"
            disabled={busy}
            onClick={() => {
              if (!QuestionnaireBodySchema.safeParse(body).success) {
                setError(
                  'Complete the title, question text and choice labels.',
                );
                return;
              }
              setConfirm('publish');
            }}
          >
            Publish active revision
          </PrimaryButton>
        </>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <ConfirmDialog
        isLoading={busy}
        confirmTestId="survey-active-confirm"
        cancelTestId="survey-active-cancel"
        open={confirm !== null}
        onOpenChange={(open) => {
          if (!open) setConfirm(null);
        }}
        title={
          confirm === 'publish'
            ? 'Publish active revision?'
            : confirm === 'close'
              ? 'Close this survey?'
              : 'Disable future invitations?'
        }
        description={
          confirm === 'publish'
            ? 'Changes apply to this event. Submitted responses keep their revision; unsubmitted drafts must use the current questions.'
            : 'Responses and queued exports are retained. No responses are deleted. Closing also stops remaining invitations and reminders.'
        }
        onConfirm={async () => {
          try {
            if (confirm === 'publish') {
              await publish.mutateAsync({
                questionnaire: body,
                expected_revision: survey.revision_id,
              });
              setEditing(false);
            } else if (confirm === 'close') await close.mutateAsync();
            else await invitations.mutateAsync(false);
            setConfirm(null);
          } catch {
            setError(
              'Change was not saved. Refresh the current revision and try again.',
            );
            setConfirm(null);
          }
        }}
      />
    </div>
  );
}
