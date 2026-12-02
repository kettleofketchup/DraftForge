import { ConfirmButton, SecondaryButton } from '~/components/ui/buttons';
import type { DraftRequest, InvitationResult } from '../schemas';

export function SurveyPrivacy({ external }: { external: boolean }) {
  return (
    <aside
      className="rounded-lg border border-border bg-base-700 p-4 text-sm flex flex-col gap-2"
      data-testid="survey-privacy"
    >
      <p>
        Your identity is not shown to organization staff, but what you write may
        identify you.
      </p>
      <p>
        Small audiences and answer contents may identify a respondent. Platform
        operators can access internal records; this is not cryptographic
        anonymity.
      </p>
      {external && (
        <p>
          Answers are also sent to the configured external integration. They are
          saved here first; external delivery may be delayed or unavailable.
        </p>
      )}
    </aside>
  );
}
export function SurveyAnswers({
  invitation,
  answers,
}: {
  invitation: InvitationResult;
  answers: DraftRequest['answers'];
}) {
  return (
    <dl className="flex flex-col gap-4 break-words">
      {Object.entries(answers)
        .filter(([, value]) => value !== undefined)
        .map(([id, value]) => {
          const question = invitation.questionnaire.questions.find(
            (q) => q.id === id,
          );
          const label = (answer: string) =>
            question?.options?.find((option) => option.id === answer)?.label ??
            answer;
          return (
            <div key={id}>
              <dt className="font-medium">
                {question?.label ?? `Previous question (${id})`}
              </dt>
              <dd className="whitespace-pre-wrap text-muted-foreground">
                {Array.isArray(value)
                  ? value.map(label).join(', ')
                  : typeof value === 'string'
                    ? label(value)
                    : value}
              </dd>
            </div>
          );
        })}
    </dl>
  );
}
export function SurveyReview({
  invitation,
  answers,
  onBack,
  onConfirm,
  pending,
}: {
  invitation: InvitationResult;
  answers: DraftRequest['answers'];
  onBack: () => void;
  onConfirm: () => void;
  pending: boolean;
}) {
  return (
    <section className="flex flex-col gap-6" data-testid="survey-review-panel">
      <h2 className="text-xl font-semibold">Review your response</h2>
      <p
        className="text-sm text-muted-foreground break-all"
        data-testid="survey-review-revision"
      >
        Question version: {invitation.revision_id}
      </p>
      <SurveyAnswers invitation={invitation} answers={answers} />
      <SurveyPrivacy external={invitation.external_delivery_configured} />
      <p>Confirm only when you are ready. Final responses cannot be edited.</p>
      <div className="flex flex-wrap gap-3">
        <SecondaryButton
          onClick={onBack}
          disabled={pending}
          data-testid="survey-back"
        >
          Back to answers
        </SecondaryButton>
        <ConfirmButton
          onClick={onConfirm}
          loading={pending}
          data-testid="survey-confirm"
        >
          Confirm final submission
        </ConfirmButton>
      </div>
    </section>
  );
}
