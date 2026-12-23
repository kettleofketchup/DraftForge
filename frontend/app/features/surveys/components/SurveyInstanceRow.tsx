import { ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import type { SurveyAccess } from '../access';
import type { SurveyInstanceResult } from '../api.generated';
import { useSurveySummary } from '../managementQueries';
import { SurveyStateBadge } from './SurveyStateBadge';
import { SurveyWorkspaceDialog } from './SurveyWorkspaceDialog';

/** One event survey: state, headline counts and the button into its workspace. */
export function SurveyInstanceRow({
  survey,
  access,
}: {
  survey: SurveyInstanceResult;
  access: SurveyAccess;
}) {
  const [open, setOpen] = useState(false);
  const summary = useSurveySummary(survey.id, access, access.canRead);
  const data = summary.data;
  return (
    <div
      className="flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-base-500 p-4 sm:flex-row sm:items-center"
      data-testid={`survey-instance-${survey.id}`}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h3 className="min-w-0 font-semibold wrap-anywhere">
            {survey.template_title}
          </h3>
          <SurveyStateBadge state={survey.state} />
        </div>
        {data && (
          <p
            className="text-sm text-muted-foreground"
            data-testid={`survey-instance-counts-${survey.id}`}
          >
            {data.completion_count} of {data.invitation_count} completed ·{' '}
            {data.response_count}{' '}
            {data.response_count === 1 ? 'response' : 'responses'}
          </p>
        )}
      </div>
      {access.canRead && (
        <SecondaryButton
          type="button"
          className="self-start sm:self-center"
          onClick={() => setOpen(true)}
          data-testid={`survey-open-${survey.id}`}
        >
          {access.canManage ? 'Manage survey' : 'View results'}
          <ChevronRight aria-hidden="true" className="size-4" />
        </SecondaryButton>
      )}
      <SurveyWorkspaceDialog
        survey={survey}
        access={access}
        open={open}
        onOpenChange={setOpen}
      />
    </div>
  );
}
