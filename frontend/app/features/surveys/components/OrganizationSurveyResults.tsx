import { useState } from 'react';
import type { EventListItem } from '~/components/events';
import type { SurveyAccess } from '../access';
import { useEventSurveys } from '../managementQueries';
import { SurveySelect } from './SurveyFields';
import { SurveyResults } from './SurveyResults';
export function OrganizationSurveyResults({
  events,
  access,
}: {
  events: EventListItem[];
  access: SurveyAccess;
}) {
  const [eventId, setEventId] = useState('');
  const surveys = useEventSurveys(Number(eventId), access, !!eventId);
  if (!access.canRead) return null;
  return (
    <section
      className="flex min-w-0 flex-col gap-4"
      data-testid="org-survey-results"
      data-sentry-block
    >
      <h2 className="text-xl font-semibold">Survey results</h2>
      <p className="text-sm text-muted-foreground">
        Organization staff can read unattributed results. Only organization
        admins can change surveys.
      </p>
      <SurveySelect
        label="Event"
        value={eventId}
        onChange={setEventId}
        options={events.map((e) => ({ value: String(e.id), label: e.name }))}
        testId="survey-results-event"
      />
      {surveys.isError && (
        <p role="alert" className="text-sm text-destructive">
          Event surveys could not be loaded.
        </p>
      )}
      {surveys.data?.surveys.map((s) => (
        <section key={s.id} className="min-w-0 rounded-lg border p-4">
          <h3 className="mb-4 font-semibold">{s.template_title}</h3>
          <SurveyResults surveyId={s.id} access={access} />
        </section>
      ))}
    </section>
  );
}
