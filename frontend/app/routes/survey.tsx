import { useParams } from 'react-router';
import { SurveyAccess } from '~/features/surveys/components/SurveyAccess';
import { SurveyForm } from '~/features/surveys/components/SurveyForm';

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
          <p role="alert">Survey unavailable.</p>
        )
      }
    </SurveyAccess>
  );
}
