import { useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import type { SurveyAccess } from '../access';
import type { RevisionSummary, SurveySummary } from '../api.generated';
import { useSurveyResults, useSurveySummary } from '../managementQueries';
import { SurveyCountList, type SurveyCount } from './SurveyCounts';
import { SurveySelect } from './SurveyFields';
import { SurveyResponseTable } from './SurveyResponseTable';
import { stateLabel } from './SurveyStateBadge';

const QUESTION_TYPES: Record<string, string> = {
  short_text: 'Short answer',
  long_text: 'Paragraph',
  single_choice: 'Single choice',
  multiple_choice: 'Multiple choice',
  rating: 'Rating',
};

function LoadError({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="text-sm text-destructive">
      {children}
    </p>
  );
}

function Stat({
  label,
  value,
  testId,
}: {
  label: string;
  value: string | number;
  testId: string;
}) {
  return (
    <div
      className="flex flex-col gap-1 rounded-lg border border-border bg-base-500 p-3"
      data-testid={testId}
    >
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function stateCounts(states: Record<string, number>): SurveyCount[] {
  return Object.entries(states).map(([state, count]) => ({
    id: state,
    label: stateLabel(state),
    count,
  }));
}

export function SurveyOverview({
  surveyId,
  access,
}: {
  surveyId: string;
  access: SurveyAccess;
}) {
  const summary = useSurveySummary(surveyId, access, access.canRead);
  if (!access.canRead) return null;
  if (summary.isError)
    return (
      <LoadError>
        Results could not be loaded. Refresh to check your access.
      </LoadError>
    );
  const data = summary.data;
  if (!data)
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading results…
      </p>
    );
  return (
    <section
      className="flex min-w-0 flex-col gap-6"
      data-testid="survey-overview"
      data-sentry-block
    >
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Invited"
          value={data.invitation_count}
          testId="survey-stat-invited"
        />
        <Stat
          label="Completed"
          value={data.completion_count}
          testId="survey-stat-completed"
        />
        <Stat
          label="Completion rate"
          value={
            data.invitation_count
              ? `${Math.round((data.completion_count / data.invitation_count) * 100)}%`
              : '—'
          }
          testId="survey-stat-rate"
        />
        <Stat
          label="Responses"
          value={data.response_count}
          testId="survey-stat-responses"
        />
      </dl>
      <Breakdowns data={data} />
    </section>
  );
}

function Breakdowns({ data }: { data: SurveySummary }) {
  const blocks = [
    {
      key: 'invitation_states',
      title: 'Invitation delivery',
      hint: 'Whether each invitation message was sent.',
    },
    {
      key: 'reminder_states',
      title: 'Reminders',
      hint: 'The one automatic reminder per person.',
    },
    {
      key: 'export_states',
      title: 'Exports',
      hint: 'Responses sent to the export connection.',
    },
  ] as const;
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {blocks.map((b) => (
        <section
          key={b.key}
          className="flex min-w-0 flex-col gap-3 rounded-lg border border-border p-4"
        >
          <div>
            <h3 className="text-sm font-medium">{b.title}</h3>
            <p className="text-xs text-muted-foreground">{b.hint}</p>
          </div>
          <SurveyCountList
            testIdPrefix={`survey-${b.key}`}
            counts={stateCounts(data[b.key])}
          />
        </section>
      ))}
    </div>
  );
}

export function SurveyResponses({
  surveyId,
  access,
}: {
  surveyId: string;
  access: SurveyAccess;
}) {
  if (!access.canRead) return null;
  return (
    <Responses
      key={`${access.orgId}:${access.viewerPk}:${surveyId}`}
      surveyId={surveyId}
      access={access}
    />
  );
}

function Responses({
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
  const revisions = summary.data?.revisions ?? [];
  const selected = revision ?? revisions[0]?.revision_id ?? '';
  const current = revisions.find((r) => r.revision_id === selected);
  const responses =
    results.data?.responses.filter((r) => r.revision_id === selected) ?? [];
  return (
    <section
      className="flex min-w-0 flex-col gap-6"
      data-testid="survey-results"
      data-sentry-block
    >
      <p className="text-sm text-muted-foreground">
        Responses are unattributed. Answers may still contain details that
        identify someone.
      </p>
      {(results.isError || summary.isError) && (
        <LoadError>
          Results could not be loaded. Refresh to check your access.
        </LoadError>
      )}
      {revisions.length > 1 && (
        <SurveySelect
          label="Questionnaire revision"
          testId="survey-result-revisions"
          value={selected}
          onChange={setRevision}
          options={revisions.map((r, i) => ({
            value: r.revision_id,
            label: `${i === 0 ? 'Current' : `Earlier (${r.revision_id.slice(0, 8)})`} · ${r.response_count} responses`,
          }))}
        />
      )}
      {current && <QuestionSummaries revision={current} />}
      <section className="flex min-w-0 flex-col gap-3">
        <h3 className="font-medium">Individual responses</h3>
        {results.isPending ? (
          <p role="status" className="text-sm text-muted-foreground">
            Loading responses…
          </p>
        ) : responses.length === 0 ? (
          <p
            className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground"
            data-testid="survey-responses-empty"
          >
            No responses yet.
          </p>
        ) : (
          <SurveyResponseTable responses={responses} />
        )}
        <Pager
          cursor={cursor}
          next={results.data?.next_cursor ?? null}
          busy={results.isFetching}
          onChange={setCursor}
          labels={['First page', 'Next page']}
        />
      </section>
    </section>
  );
}

function QuestionSummaries({ revision }: { revision: RevisionSummary }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {revision.questionnaire.questions.map((question) => {
        const stats = revision.questions.find(
          (q) => q.question_id === question.id,
        );
        const answered = stats?.answered_count ?? 0;
        const isChoice =
          question.type === 'single_choice' ||
          question.type === 'multiple_choice';
        const counts: SurveyCount[] = isChoice
          ? (question.options ?? []).map((o) => ({
              id: o.id,
              label: o.label,
              count: stats?.distribution[o.id] ?? 0,
            }))
          : Object.entries(stats?.distribution ?? {})
              .sort(([a], [b]) =>
                a.localeCompare(b, undefined, { numeric: true }),
              )
              .map(([value, count]) => ({ id: value, label: value, count }));
        return (
          <section
            key={question.id}
            className="flex min-w-0 flex-col gap-3 rounded-lg border border-border p-4"
            data-testid={`survey-question-summary-${question.id}`}
          >
            <div className="min-w-0">
              <h3 className="font-medium wrap-anywhere">{question.label}</h3>
              <p className="text-xs text-muted-foreground">
                {QUESTION_TYPES[question.type] ?? question.type} · {answered}{' '}
                answered
              </p>
            </div>
            {counts.length > 0 && (
              <SurveyCountList
                testIdPrefix={`survey-question-${question.id}`}
                counts={counts}
                total={answered || undefined}
              />
            )}
          </section>
        );
      })}
    </div>
  );
}

/** Cursor pager; renders nothing while there is only one page. */
export function Pager({
  cursor,
  next,
  busy,
  onChange,
  labels,
}: {
  cursor: string | null;
  next: string | null;
  busy: boolean;
  onChange: (cursor: string | null) => void;
  labels: [string, string];
}) {
  if (cursor === null && next === null) return null;
  return (
    <div className="flex flex-wrap gap-2">
      <SecondaryButton
        type="button"
        disabled={cursor === null || busy}
        onClick={() => onChange(null)}
      >
        {labels[0]}
      </SecondaryButton>
      <SecondaryButton
        type="button"
        disabled={next === null || busy}
        onClick={() => onChange(next)}
      >
        {labels[1]}
      </SecondaryButton>
    </div>
  );
}
