import { PendingSurveys } from '~/features/surveys/components/PendingSurveys';
import { SurveyAccess } from '~/features/surveys/components/SurveyAccess';

export function meta() {
  return [
    { title: 'Your surveys | DraftForge' },
    { name: 'robots', content: 'noindex, nofollow' },
  ];
}
export default function SurveysRoute() {
  return (
    <SurveyAccess>
      {(viewerPk) => (
        <main className="mx-auto flex w-full max-w-4xl flex-col gap-6 p-4 sm:p-6">
          <header>
            <h1 className="text-2xl font-semibold">Your pending surveys</h1>
            <p className="text-muted-foreground">
              Private event feedback, available here even if your Discord
              invitation did not arrive.
            </p>
          </header>
          <PendingSurveys viewerPk={viewerPk} />
        </main>
      )}
    </SurveyAccess>
  );
}
