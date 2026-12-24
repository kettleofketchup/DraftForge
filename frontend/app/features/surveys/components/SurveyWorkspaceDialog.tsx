import {
  LayoutDashboard,
  MessageSquareText,
  PencilLine,
  Send,
} from 'lucide-react';
import { useState } from 'react';
import {
  useSectionSidebarLayout,
  type SettingsSection,
} from '~/components/patterns/SectionSidebarLayout';
import { DIALOG_WIDE_CSS } from '~/components/reusable/modal';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import { ScrollArea } from '~/components/ui/scroll-area';
import { cn } from '~/lib/utils';
import type { SurveyAccess } from '../access';
import type { SurveyInstanceResult } from '../api.generated';
import { ActiveSurveyEditor } from './ActiveSurveyEditor';
import { SurveyDeliverySummary } from './SurveyDeliverySummary';
import { SurveyOverview, SurveyResponses } from './SurveyResults';
import { SurveyStateBadge } from './SurveyStateBadge';

export type SurveyWorkspaceSection =
  | 'overview'
  | 'responses'
  | 'delivery'
  | 'manage';

export function SurveyWorkspaceDialog({
  survey,
  access,
  open,
  onOpenChange,
}: {
  survey: SurveyInstanceResult;
  access: SurveyAccess;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  if (!open || !access.canRead) return null;
  return (
    <Workspace survey={survey} access={access} onOpenChange={onOpenChange} />
  );
}

function Workspace({
  survey,
  access,
  onOpenChange,
}: {
  survey: SurveyInstanceResult;
  access: SurveyAccess;
  onOpenChange: (open: boolean) => void;
}) {
  const [section, setSection] = useState<SurveyWorkspaceSection>('overview');
  const sections: SettingsSection<SurveyWorkspaceSection>[] = [
    {
      value: 'overview',
      label: 'Overview',
      icon: LayoutDashboard,
      mountPolicy: 'active',
      content: <SurveyOverview surveyId={survey.id} access={access} />,
    },
    {
      value: 'responses',
      label: 'Responses',
      icon: MessageSquareText,
      mountPolicy: 'visited',
      content: <SurveyResponses surveyId={survey.id} access={access} />,
    },
    ...(access.canManage
      ? ([
          {
            value: 'delivery',
            label: 'Delivery',
            icon: Send,
            mountPolicy: 'active',
            content: (
              <SurveyDeliverySummary surveyId={survey.id} access={access} />
            ),
          },
          {
            value: 'manage',
            label: 'Edit and close',
            icon: PencilLine,
            mountPolicy: 'visited',
            content: <ActiveSurveyEditor survey={survey} access={access} />,
          },
        ] satisfies SettingsSection<SurveyWorkspaceSection>[])
      : []),
  ];
  const { frame, panels, isMobile } = useSectionSidebarLayout({
    open: true,
    sections,
    testIdPrefix: 'survey-workspace',
    searchable: false,
    navLabel: 'Survey sections',
    sidebarWidth: '13rem',
    value: section,
    onValueChange: setSection,
  });
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent
        className={cn(DIALOG_WIDE_CSS)}
        data-testid="survey-workspace"
        data-sentry-block
      >
        <DialogHeader>
          <div className="flex min-w-0 flex-wrap items-center gap-2 pr-8">
            <DialogTitle className="min-w-0 wrap-anywhere">
              {survey.template_title}
            </DialogTitle>
            <SurveyStateBadge
              state={survey.state}
              testId="survey-workspace-state"
            />
          </div>
          <DialogDescription>{survey.event_name}</DialogDescription>
        </DialogHeader>
        {frame(
          <ScrollArea
            data-testid="survey-workspace-body"
            className={cn(
              'min-h-0 flex-1 overflow-hidden',
              isMobile ? '-mx-6' : '-mr-6',
            )}
            viewportProps={{
              className: isMobile ? 'px-7 py-1' : 'py-1 pl-1 pr-7',
            }}
          >
            {panels}
          </ScrollArea>,
        )}
      </DialogContent>
    </Dialog>
  );
}
