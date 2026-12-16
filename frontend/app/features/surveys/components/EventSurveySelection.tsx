import { useState } from 'react';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import type { SurveyAccess } from '../access';
import {
  useEventSurveys,
  useSetSurveySelection,
  useSurveyTemplates,
} from '../managementQueries';
import { ActiveSurveyEditor } from './ActiveSurveyEditor';
import { SurveyToggle } from './SurveyFields';
import { SurveyResults } from './SurveyResults';
export function EventSurveySelection({
  eventId,
  access,
}: {
  eventId: number;
  access: SurveyAccess;
}) {
  if (!access.canRead) return null;
  return (
    <EventSurveyPanel
      key={`${access.orgId}:${access.viewerPk}:${eventId}`}
      eventId={eventId}
      access={access}
    />
  );
}
function EventSurveyPanel({
  eventId,
  access,
}: {
  eventId: number;
  access: SurveyAccess;
}) {
  const query = useEventSurveys(eventId, access);
  const templates = useSurveyTemplates(access.orgId, access, access.canManage);
  const save = useSetSurveySelection(eventId, access);
  const [selection, setSelection] = useState<string[] | null>(null);
  const [message, setMessage] = useState('');
  const data = query.data;
  const selected = selection ?? data?.template_ids ?? [];
  if (query.isError || templates.isError)
    return (
      <p role="alert" className="text-sm text-destructive">
        Survey access is unavailable. Refresh to check your permissions.
      </p>
    );
  if (!data) return <p role="status">Loading event surveys…</p>;
  const locked = !data.selection_editable || save.isPending;
  return (
    <section
      className="flex min-w-0 flex-col gap-4"
      data-testid="event-surveys"
      data-sentry-block
    >
      <h3 className="text-lg font-semibold">Event surveys</h3>
      {access.canManage && (
        <>
          <p className="text-sm text-muted-foreground">
            Selection locks at first in-app publication or DM send-start, not
            when the cohort freezes. Changes are allowed during the delivery
            delay.
          </p>
          {!data.selection_editable && (
            <p role="status">Delivery has started. Selection is locked.</p>
          )}
          {(templates.data ?? [])
            .filter((t) => !t.archived && t.enabled)
            .map((t) => (
              <SurveyToggle
                key={t.id}
                label={t.questionnaire.title}
                checked={selected.includes(t.id)}
                onChange={(checked) =>
                  setSelection(
                    checked
                      ? [...selected, t.id]
                      : selected.filter((id) => id !== t.id),
                  )
                }
                disabled={locked}
                testId={`survey-select-${t.id}`}
              />
            ))}
          <div className="flex flex-wrap gap-2">
            <SecondaryButton
              type="button"
              disabled={locked || !templates.data}
              onClick={() => setSelection([])}
              data-testid="survey-selection-clear"
            >
              Clear selection
            </SecondaryButton>
            <PrimaryButton
              type="button"
              disabled={locked || selection === null || !templates.data}
              data-testid="survey-selection-save"
              onClick={async () => {
                setMessage('');
                try {
                  await save.mutateAsync({ template_ids: selected });
                  setSelection(null);
                  setMessage('Selection saved.');
                } catch {
                  setSelection(null);
                  setMessage(
                    'Selection was not saved. Refreshing current selection; delivery may have started.',
                  );
                }
              }}
            >
              Save selection
            </PrimaryButton>
          </div>
          {message && <p role="status">{message}</p>}
        </>
      )}
      {data.surveys
        .filter((s) => s.selection_active)
        .map((s) => (
          <section
            key={s.id}
            className="flex min-w-0 flex-col gap-4 rounded-lg border p-4"
          >
            <h4 className="font-semibold">{s.template_title}</h4>
            <p className="text-sm">State: {s.state}</p>
            {access.canManage && (
              <ActiveSurveyEditor survey={s} access={access} />
            )}
            <SurveyResults surveyId={s.id} access={access} />
          </section>
        ))}
    </section>
  );
}
