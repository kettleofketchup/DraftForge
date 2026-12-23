import { zodResolver } from '@hookform/resolvers/zod';
import { isAxiosError } from 'axios';
import { CircleAlert, CircleCheck, PauseCircle } from 'lucide-react';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router';
import { SecondaryButton, SubmitButton } from '~/components/ui/buttons';
import { Form } from '~/components/ui/form';
import { useUserStore } from '~/store/userStore';
import { surveyErrorMessage as message } from '../errors';
import {
  useSaveSurveyDraft,
  useSubmitSurvey,
  useSurveyInvitation,
} from '../queries';
import {
  answerSchema,
  type DraftRequest,
  type InvitationResult,
} from '../schemas';
import { SurveyLoading, SurveyNotice, SurveyPage } from './SurveyLayout';
import { SurveyQuestion } from './SurveyQuestion';
import { SurveyAnswers, SurveyPrivacy, SurveyReview } from './SurveyReview';

type Answers = DraftRequest['answers'];
const clean = (answers: Answers): Answers =>
  Object.fromEntries(
    Object.entries(answers).filter(([, value]) => value !== undefined),
  );
export function SurveyForm({
  viewerPk,
  invitationId,
}: {
  viewerPk: number;
  invitationId: string;
}) {
  const viewer = useUserStore((state) => state.currentUser?.pk);
  const status = useUserStore((state) => state.currentUserStatus);
  if (viewer !== viewerPk || status !== 'resolved') return null;
  return (
    <SurveyInvitation
      key={`${viewerPk}:${invitationId}`}
      viewerPk={viewerPk}
      invitationId={invitationId}
    />
  );
}
function SurveyInvitation({
  viewerPk,
  invitationId,
}: {
  viewerPk: number;
  invitationId: string;
}) {
  const query = useSurveyInvitation(viewerPk, invitationId);
  if (query.isPending) return <SurveyLoading label="Loading survey…" />;
  if (!query.data)
    return (
      <SurveyPage>
        <SurveyNotice
          tone="error"
          role="alert"
          icon={<CircleAlert />}
          title="Survey unavailable"
          actions={<BackToSurveys />}
        >
          {message(query.error)}
        </SurveyNotice>
      </SurveyPage>
    );
  if (query.data.submitted) return <Receipt />;
  return (
    <>
      <SurveyEditor
        invitation={query.data}
        viewerPk={viewerPk}
        refresh={() => query.refetch()}
        blocked={query.isError}
      />
      {query.isError && (
        <SurveyPage className="pt-0 sm:pt-0">
          <p role="alert" className="text-destructive">
            {message(query.error)}
          </p>
        </SurveyPage>
      )}
    </>
  );
}
function BackToSurveys() {
  return (
    <SecondaryButton asChild>
      <Link to="/surveys">Back to your surveys</Link>
    </SecondaryButton>
  );
}
function Receipt() {
  return (
    <SurveyPage>
      <SurveyNotice
        tone="success"
        role="status"
        data-testid="survey-receipt"
        icon={<CircleCheck />}
        title="Thanks for your feedback"
        actions={<BackToSurveys />}
      >
        Your response has been submitted.
      </SurveyNotice>
    </SurveyPage>
  );
}
function SurveyEditor({
  invitation,
  viewerPk,
  refresh,
  blocked,
}: {
  invitation: InvitationResult;
  viewerPk: number;
  refresh: () => Promise<unknown>;
  blocked: boolean;
}) {
  const [snapshot, setSnapshot] = useState(() =>
    invitation.draft && invitation.draft.revision_id !== invitation.revision_id
      ? {
          ...invitation,
          revision_id: invitation.draft.revision_id,
          questionnaire: { ...invitation.questionnaire, questions: [] },
        }
      : invitation,
  );
  const [reviewAnswers, setReviewAnswers] = useState<Answers | null>(null);
  const [recovery, setRecovery] = useState<
    {
      invitation: InvitationResult;
      answers: Answers;
    }[]
  >([]);
  const [conflict, setConflict] = useState(
    Boolean(
      invitation.draft &&
      invitation.draft.revision_id !== invitation.revision_id,
    ),
  );
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const draft = useSaveSurveyDraft(viewerPk, invitation.invitation_id);
  const submit = useSubmitSurvey(viewerPk, invitation.invitation_id);
  const form = useForm<{ answers: Answers }>({
    defaultValues: { answers: invitation.draft?.answers ?? {} },
    resolver: (values, context, options) =>
      zodResolver(answerSchema(snapshot.questionnaire))(
        { answers: clean(values.answers) },
        context,
        options,
      ),
  });
  const pending = draft.isPending || submit.isPending;
  const stale = conflict || invitation.revision_id !== snapshot.revision_id;
  async function failed(reason: unknown) {
    setError(message(reason));
    if (isAxiosError(reason) && reason.response?.status === 409) {
      setConflict(true);
      setReviewAnswers(null);
      await refresh();
    }
  }
  async function save() {
    setError(null);
    setSaved(false);
    const answers = clean(form.getValues('answers'));
    const parsed = answerSchema(snapshot.questionnaire, true).safeParse({
      answers,
    });
    if (!parsed.success) {
      for (const issue of parsed.error.issues)
        form.setError(`answers.${String(issue.path[1])}`, {
          message: issue.message,
        });
      return;
    }
    try {
      await draft.mutateAsync({ revision_id: snapshot.revision_id, answers });
      setSaved(true);
    } catch (reason) {
      await failed(reason);
    }
  }
  async function confirm() {
    if (!reviewAnswers || stale) return;
    setError(null);
    try {
      await submit.mutateAsync({
        revision_id: snapshot.revision_id,
        answers: reviewAnswers,
        confirmed: true,
      });
      setSubmitted(true);
      form.reset({ answers: {} });
      setRecovery([]);
      setReviewAnswers(null);
    } catch (reason) {
      await failed(reason);
    }
  }
  if (submitted) return <Receipt />;
  const unavailable = blocked || !invitation.can_respond;
  return (
    <SurveyPage data-testid="survey-form">
      <header className="flex flex-col gap-1">
        <p className="text-sm text-muted-foreground">{invitation.event_name}</p>
        <h1 className="text-2xl font-semibold">
          {invitation.questionnaire.title}
        </h1>
        {invitation.questionnaire.description && (
          <p className="text-muted-foreground">
            {invitation.questionnaire.description}
          </p>
        )}
      </header>
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
      {unavailable && (
        <SurveyNotice
          tone="warning"
          role="status"
          data-testid="survey-unavailable"
          icon={<PauseCircle />}
          title={
            invitation.state === 'open'
              ? 'This survey is not available to you'
              : `This survey is ${invitation.state}`
          }
          actions={<BackToSurveys />}
        >
          Answers cannot be saved or submitted right now.
        </SurveyNotice>
      )}
      {recovery.map((previous, index) => (
        <section
          key={index}
          className="flex flex-col gap-3 rounded-lg border border-border bg-base-500 p-4"
          data-testid="survey-recovered-answers"
          data-revision={previous.invitation.revision_id}
        >
          <h2 className="font-semibold">
            Previous answers — copy manually if still relevant
          </h2>
          <SurveyAnswers
            invitation={previous.invitation}
            answers={previous.answers}
          />
        </section>
      ))}
      {stale ? (
        <section
          className="flex flex-col gap-4"
          data-testid="survey-stale"
          data-revision={snapshot.revision_id}
        >
          <h2 className="text-xl font-semibold">
            This survey changed or is no longer available.
          </h2>
          <p>
            Your original answers are preserved below. Review the current
            questions and manually reconcile your answers; nothing will be
            transferred or submitted automatically.
          </p>
          <SurveyAnswers
            invitation={snapshot}
            answers={clean(form.getValues('answers'))}
          />
          {!unavailable &&
            invitation.revision_id !==
              (invitation.draft?.revision_id ?? snapshot.revision_id) && (
              <SecondaryButton
                data-testid="survey-use-current"
                onClick={() => {
                  const preserved = {
                    invitation: snapshot,
                    answers: clean(form.getValues('answers')),
                  };
                  setRecovery((previous) => [...previous, preserved]);
                  setSnapshot(invitation);
                  form.reset({ answers: {} });
                  setConflict(false);
                  setError(null);
                  setSaved(false);
                }}
              >
                Start current questions
              </SecondaryButton>
            )}
          <SecondaryButton
            onClick={() => void refresh()}
            data-testid="survey-refresh"
          >
            Refresh availability
          </SecondaryButton>
        </section>
      ) : reviewAnswers && !unavailable ? (
        <SurveyReview
          invitation={snapshot}
          answers={reviewAnswers}
          pending={pending}
          onBack={() => setReviewAnswers(null)}
          onConfirm={() => void confirm()}
        />
      ) : !unavailable ? (
        <>
          <SurveyPrivacy external={invitation.external_delivery_configured} />
          <Form {...form}>
            <form
              className="flex flex-col gap-6"
              onSubmit={form.handleSubmit(({ answers }) => {
                setSaved(false);
                setError(null);
                setReviewAnswers(clean(answers));
              })}
            >
              <fieldset
                disabled={pending}
                className="flex min-w-0 flex-col gap-6"
              >
                <legend className="sr-only">Survey answers</legend>
                {snapshot.questionnaire.questions.map((question) => (
                  <SurveyQuestion
                    key={question.id}
                    question={question}
                    control={form.control}
                  />
                ))}
              </fieldset>
              {saved && (
                <p role="status" className="text-sm text-success">
                  Draft saved.
                </p>
              )}
              <div className="flex flex-wrap gap-3">
                <SecondaryButton
                  type="button"
                  disabled={pending}
                  data-testid="survey-save"
                  onClick={() => void save()}
                >
                  Save draft
                </SecondaryButton>
                <SubmitButton disabled={pending} data-testid="survey-review">
                  Review answers
                </SubmitButton>
              </div>
            </form>
          </Form>
        </>
      ) : null}
    </SurveyPage>
  );
}
