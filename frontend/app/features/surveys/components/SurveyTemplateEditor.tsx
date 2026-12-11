import type { ApiConnection } from '~/features/api-tokens/connectionSchemas';
import type { TemplatePublishBody } from '../api.generated';
import { QuestionnaireEditor } from './QuestionnaireEditor';
import { SurveyNumber, SurveySelect, SurveyToggle } from './SurveyFields';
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
        options={['attendees', 'staff', 'both'].map((v) => ({
          value: v,
          label: v,
        }))}
        onChange={(audience) =>
          onChange({
            ...value,
            audience: audience as TemplatePublishBody['audience'],
          })
        }
        testId="survey-audience"
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SurveyNumber
          label="Delivery delay (seconds)"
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
        <SurveyNumber
          label="Response window (seconds, 1–90 days)"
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
        <SurveyNumber
          label="One reminder after (seconds; blank disables)"
          testId="survey-reminder"
          min={1}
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
          {connections.find((c) => c.id === value.export_connection_id)
            ?.survey_export_available
            ? 'Exports require an enabled connection, survey direction and valid authorization.'
            : 'Survey export unavailable: durable receiver storage is not enabled. Responses remain in DraftForge; export intent is held.'}{' '}
          Existing surveys retain their original destination.
        </p>
      )}
    </div>
  );
}
