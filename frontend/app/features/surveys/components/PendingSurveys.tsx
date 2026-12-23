import { ClipboardCheck, ClipboardList } from 'lucide-react';
import { Link } from 'react-router';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { Spinner } from '~/components/ui/spinner';
import { surveyErrorMessage } from '../errors';
import { usePendingSurveys } from '../queries';
import { SurveyNotice } from './SurveyLayout';

export function PendingSurveys({ viewerPk }: { viewerPk: number }) {
  const query = usePendingSurveys(viewerPk);
  if (query.isPending)
    return (
      <p
        role="status"
        className="flex items-center justify-center gap-2 py-12 text-muted-foreground"
      >
        <Spinner aria-hidden="true" role="presentation" />
        Loading pending surveys…
      </p>
    );
  if (query.isError)
    return (
      <div className="flex flex-col gap-3">
        <p role="alert" className="text-destructive">
          {surveyErrorMessage(query.error)}
        </p>
        <SecondaryButton onClick={() => void query.refetch()}>
          Try again
        </SecondaryButton>
      </div>
    );
  if (query.data.length === 0)
    return (
      <SurveyNotice
        icon={<ClipboardCheck />}
        title="You're all caught up"
        data-testid="pending-surveys-empty"
      >
        No pending surveys.
      </SurveyNotice>
    );
  return (
    <div className="grid gap-4 sm:grid-cols-2" data-testid="pending-surveys">
      {query.data.map((survey) => (
        <section
          key={survey.invitation_id}
          className="flex min-w-0 flex-col items-start gap-3 rounded-xl border border-border bg-base-500 p-5"
        >
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <ClipboardList aria-hidden="true" className="size-4 text-primary" />
            {survey.event_name}
          </p>
          <h2 className="text-lg font-semibold break-words">
            {survey.template_title}
          </h2>
          <p className="text-sm text-muted-foreground">
            {survey.draft
              ? 'Continue your private draft.'
              : 'Share your event feedback.'}
          </p>
          <PrimaryButton asChild className="mt-auto">
            <Link
              to={`/surveys/${survey.invitation_id}`}
              data-testid={`pending-survey-${survey.invitation_id}`}
            >
              Open survey
            </Link>
          </PrimaryButton>
        </section>
      ))}
    </div>
  );
}
