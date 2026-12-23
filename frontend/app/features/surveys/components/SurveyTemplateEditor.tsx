import type { ApiConnection } from '~/features/api-tokens/connectionSchemas';
import type { TemplatePublishBody } from '../api.generated';
import { QuestionnaireEditor } from './QuestionnaireEditor';
import { SurveyDuration, SurveySelect, SurveyToggle } from './SurveyFields';
const AUDIENCES: { value: TemplatePublishBody['audience']; label: string }[] = [
  { value: 'attendees', label: 'Attendees' },
  { value: 'staff', label: 'Staff and helpers' },
  { value: 'both', label: 'Attendees and staff' },
];
function exportStatus(id: number, connections: ApiConnection[]): string {
  const connection = connections.find((c) => c.id === id);
  if (!connection)
    return `Exports to connection #${id}. You need API access to view or change its details.`;
  return connection.survey_export_available
    ? 'Exports require an enabled connection, survey direction and valid authorization.'
    : 'Survey export unavailable: durable receiver storage is not enabled. Responses remain in DraftForge; export intent is held.';
}
export function SurveyTemplateEditor({
  value,
  onChange,
  connections,
}: {
  value: TemplatePublishBody;
  onChange: (value: TemplatePublishBody) => void;
  connections: ApiConnection[];
}) {
  return (
    <div
      className="flex min-w-0 flex-col gap-4"
      data-testid="survey-template-editor"
      onKeyDown={(e) => {
        if (e.key === 'Enter' && e.target instanceof HTMLInputElement)
          e.preventDefault();
      }}
    >
      <p className="text-sm text-muted-foreground">
        Template changes apply to future event surveys only. Publish an explicit
        active revision from an event to change an existing survey.
      </p>
      <QuestionnaireEditor
        value={value.questionnaire}
        onChange={(questionnaire) => onChange({ ...value, questionnaire })}
      />
      <SurveySelect
        label="Audience"
        value={value.audience}
        options={AUDIENCES}
        onChange={(audience) =>
          onChange({
            ...value,
            audience: audience as TemplatePublishBody['audience'],
          })
        }
        testId="survey-audience"
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SurveyDuration
          label="Send after the event ends"
          unit="hours"
          testId="survey-delay"
          value={value.timing.delay_seconds}
          max={2592000}
          onChange={(v) =>
            onChange({
              ...value,
              timing: { ...value.timing, delay_seconds: v ?? 0 },
            })
          }
        />
        <SurveyDuration
          label="Open for (1–90 days)"
          unit="days"
          testId="survey-window"
          min={86400}
          max={7776000}
          value={value.timing.window_seconds}
          onChange={(v) =>
            onChange({
              ...value,
              timing: { ...value.timing, window_seconds: v ?? 0 },
            })
          }
        />
        <SurveyDuration
          label="One reminder after (blank for none)"
          unit="hours"
          testId="survey-reminder"
          allowBlank
          value={value.timing.reminder_after_seconds}
          onChange={(reminder_after_seconds) =>
            onChange({
              ...value,
              timing: { ...value.timing, reminder_after_seconds },
            })
          }
        />
      </div>
      <SurveyToggle
        label="Enabled for future invitations"
        checked={value.enabled}
        onChange={(enabled) => onChange({ ...value, enabled })}
        testId="survey-template-enabled"
      />
      <SurveyToggle
        label="Select by default on events"
        checked={value.default_selected}
        onChange={(default_selected) =>
          onChange({ ...value, default_selected })
        }
        testId="survey-template-default"
      />
      <SurveySelect
        label="Export connection (this organization)"
        value={String(value.export_connection_id ?? 'none')}
        options={[
          { value: 'none', label: 'No export' },
          ...connections
            .filter((c) => !c.archived_at)
            .map((c) => ({ value: String(c.id), label: c.name })),
          ...(value.export_connection_id !== null &&
          !connections.some((c) => c.id === value.export_connection_id)
            ? [
                {
                  value: String(value.export_connection_id),
                  label: `Connection #${value.export_connection_id}`,
                },
              ]
            : []),
        ]}
        onChange={(id) =>
          onChange({
            ...value,
            export_connection_id: id === 'none' ? null : Number(id),
          })
        }
        testId="survey-export-connection"
      />
      {value.export_connection_id !== null && (
        <p role="status" className="text-sm text-muted-foreground">
          {exportStatus(value.export_connection_id, connections)} Existing
          surveys retain their original destination.
        </p>
      )}
    </div>
  );
}
