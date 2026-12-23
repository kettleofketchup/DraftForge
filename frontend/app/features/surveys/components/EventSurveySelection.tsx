import { Lock } from 'lucide-react';
import { useState } from 'react';
import { Badge } from '~/components/ui/badge';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '~/components/ui/card';
import { cn } from '~/lib/utils';
import type { SurveyAccess } from '../access';
import {
  useEventSurveys,
  useSetSurveySelection,
  useSurveyTemplates,
} from '../managementQueries';
import { ActiveSurveyEditor } from './ActiveSurveyEditor';
import { SurveyToggle } from './SurveyFields';
import { SurveyResults } from './SurveyResults';
const STATES: Record<string, { label: string; className: string }> = {
  waiting: {
    label: 'Waiting for the event to end',
    className: 'border-border text-muted-foreground',
  },
  scheduled: {
    label: 'Scheduled',
    className: 'border-primary/50 text-primary',
  },
  open: { label: 'Open', className: 'border-success/50 text-success' },
  paused: { label: 'Paused', className: 'border-warning/50 text-warning' },
  closed: { label: 'Closed', className: 'border-border text-muted-foreground' },
  cancelled: {
    label: 'Cancelled',
    className: 'border-destructive/50 text-destructive',
  },
};
function SurveyStateBadge({ state }: { state: string }) {
  const known = STATES[state];
  return (
    <Badge
      variant="outline"
      className={cn(known?.className)}
      data-testid="event-survey-state"
    >
      {known?.label ?? state}
    </Badge>
  );
}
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
      <p role="alert" className="mb-4 text-sm text-destructive">
        Survey access is unavailable. Refresh to check your permissions.
      </p>
    );
  if (!data)
    return (
      <p role="status" className="mb-4 text-sm text-muted-foreground">
        Loading event surveys…
      </p>
    );
  const locked = !data.selection_editable || save.isPending;
  return (
    <Card
      className="mb-4 min-w-0"
      data-testid="event-surveys"
      data-sentry-block
    >
      <CardHeader>
        <CardTitle>Event surveys</CardTitle>
        {access.canManage && (
          <CardDescription>
            Selection locks at first in-app publication or DM send-start, not
            when the cohort freezes. Changes are allowed during the delivery
            delay.
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="flex min-w-0 flex-col gap-4">
        {access.canManage && (
          <>
            {!data.selection_editable && (
              <p
                role="status"
                className="flex items-center gap-2 text-sm text-warning"
              >
                <Lock aria-hidden="true" className="size-4 shrink-0" />
                Delivery has started. Selection is locked.
              </p>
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
            {message && (
              <p role="status" className="text-sm text-muted-foreground">
                {message}
              </p>
            )}
          </>
        )}
        {data.surveys
          .filter((s) => s.selection_active)
          .map((s) => (
            <section
              key={s.id}
              className="flex min-w-0 flex-col gap-4 rounded-lg border border-border bg-base-500 p-4"
            >
              <div className="flex flex-wrap items-center gap-2">
                <h4 className="font-semibold">{s.template_title}</h4>
                <SurveyStateBadge state={s.state} />
              </div>
              {access.canManage && (
                <ActiveSurveyEditor survey={s} access={access} />
              )}
              <SurveyResults surveyId={s.id} access={access} />
            </section>
          ))}
      </CardContent>
    </Card>
  );
}
