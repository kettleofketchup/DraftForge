import { CircleAlert } from 'lucide-react';
import { useParams } from 'react-router';
import { SurveyAccess } from '~/features/surveys/components/SurveyAccess';
import { SurveyForm } from '~/features/surveys/components/SurveyForm';
import {
  SurveyNotice,
  SurveyPage,
} from '~/features/surveys/components/SurveyLayout';

export function meta() {
  return [
    { title: 'Private survey | DraftForge' },
    { name: 'robots', content: 'noindex, nofollow' },
  ];
}
export default function SurveyRoute() {
  const { invitationId } = useParams();
  return (
    <SurveyAccess>
      {(viewerPk) =>
        invitationId ? (
          <SurveyForm
            key={`${viewerPk}:${invitationId}`}
            viewerPk={viewerPk}
            invitationId={invitationId}
          />
        ) : (
          <SurveyPage>
            <SurveyNotice
              tone="error"
              role="alert"
              icon={<CircleAlert />}
              title="Survey unavailable."
            />
          </SurveyPage>
        )
      }
    </SurveyAccess>
  );
}
