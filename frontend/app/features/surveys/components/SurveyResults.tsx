import { useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import type { SurveyAccess } from '../access';
import { useSurveyResults, useSurveySummary } from '../managementQueries';
import { SurveyCountTable } from './SurveyCountTable';
import { SurveyDeliverySummary } from './SurveyDeliverySummary';
import { SurveySelect } from './SurveyFields';
import { SurveyResponseTable } from './SurveyResponseTable';
export function SurveyResults({
  surveyId,
  access,
}: {
  surveyId: string;
  access: SurveyAccess;
}) {
  if (!access.canRead) return null;
  return (
    <Results
      key={`${access.orgId}:${access.viewerPk}:${surveyId}`}
      surveyId={surveyId}
      access={access}
    />
  );
}
function Results({
  surveyId,
  access,
}: {
  surveyId: string;
  access: SurveyAccess;
}) {
  const [cursor, setCursor] = useState<string | null>(null);
  const [revision, setRevision] = useState<string | null>(null);
  const results = useSurveyResults(surveyId, access, true, cursor);
  const summary = useSurveySummary(surveyId, access);
  const selected = revision ?? summary.data?.revisions[0]?.revision_id ?? '';
  const current = summary.data?.revisions.find(
    (r) => r.revision_id === selected,
  );
  return (
    <section
      className="flex min-w-0 flex-col gap-4"
      data-testid="survey-results"
      data-sentry-block
    >
      <h4 className="font-semibold">Unattributed responses</h4>
      <p className="text-sm text-muted-foreground">
        Response UUIDs and answers only. Questions may contain identifying
        details supplied by respondents. Revisions are shown separately.
      </p>
      {(results.isError || summary.isError) && (
        <p role="alert" className="text-sm text-destructive">
          Results could not be loaded. Refresh to check your access.
        </p>
      )}
      {summary.data && (
        <>
          <SurveyCountTable
            testIdPrefix="survey-totals"
            counts={[
              { label: 'Invitations', count: summary.data.invitation_count },
              { label: 'Completed', count: summary.data.completion_count },
              { label: 'Responses', count: summary.data.response_count },
            ]}
          />
          {(
            ['invitation_states', 'reminder_states', 'export_states'] as const
          ).map((kind) => (
            <section key={kind}>
              <h5 className="mb-2 text-sm font-medium">
                {kind.replaceAll('_', ' ')}
              </h5>
              <SurveyCountTable
                testIdPrefix={`survey-${kind}`}
                counts={Object.entries(summary.data![kind]).map(
                  ([label, count]) => ({ label, count }),
                )}
              />
            </section>
          ))}
          {summary.data.revisions.length > 0 && (
            <SurveySelect
              label="Questionnaire revision"
              testId="survey-result-revisions"
              value={selected}
              onChange={setRevision}
              options={summary.data.revisions.map((r) => ({
                value: r.revision_id,
                label: `Revision ${r.revision_id.slice(0, 8)} · ${r.response_count} responses`,
              }))}
            />
          )}
          {current && (
            <div className="flex flex-col gap-2">
              <p className="break-all text-xs text-muted-foreground">
                Revision {current.revision_id}
              </p>
              {current.questions.map((q) => (
                <div key={q.question_id} className="text-sm">
                  <p>
                    {
                      current.questionnaire.questions.find(
                        (item) => item.id === q.question_id,
                      )?.label
                    }{' '}
                    · {q.answered_count} answered
                  </p>
                  <SurveyCountTable
                    testIdPrefix={`survey-question-${q.question_id}`}
                    counts={Object.entries(q.distribution).map(
                      ([option, count]) => ({
                        id: option,
                        label:
                          current.questionnaire.questions
                            .find((item) => item.id === q.question_id)
                            ?.options?.find((o) => o.id === option)?.label ??
                          option,
                        count,
                      }),
                    )}
                  />
                </div>
              ))}
            </div>
          )}
        </>
      )}
      {results.isPending && <p role="status">Loading responses…</p>}
      <SurveyResponseTable
        responses={
          results.data?.responses.filter((r) => r.revision_id === selected) ??
          []
        }
      />
      <div className="flex flex-wrap gap-2">
        <SecondaryButton
          type="button"
          disabled={cursor === null || results.isFetching}
          onClick={() => setCursor(null)}
        >
          First page
        </SecondaryButton>
        <SecondaryButton
          type="button"
          disabled={!results.data?.next_cursor || results.isFetching}
          onClick={() => setCursor(results.data?.next_cursor ?? null)}
        >
          Next page
        </SecondaryButton>
      </div>
      {access.canManage && (
        <SurveyDeliverySummary surveyId={surveyId} access={access} />
      )}
    </section>
  );
}
