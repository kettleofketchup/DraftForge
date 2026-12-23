import { useId } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { Textarea } from '~/components/ui/textarea';
import type { QuestionnaireBody, SurveyQuestion } from '../api.generated';
import { SurveySelect, SurveyToggle } from './SurveyFields';
const TYPES: { value: SurveyQuestion['type']; label: string }[] = [
  { value: 'short_text', label: 'Short answer' },
  { value: 'long_text', label: 'Paragraph' },
  { value: 'single_choice', label: 'Single choice' },
  { value: 'multiple_choice', label: 'Multiple choice' },
  { value: 'rating', label: 'Rating' },
];
export function emptyQuestionnaire(): QuestionnaireBody {
  return {
    title: '',
    description: '',
    questions: [
      {
        id: crypto.randomUUID(),
        type: 'long_text',
        label: '',
        description: '',
        required: false,
      },
    ],
  };
}
export function QuestionnaireEditor({
  value,
  onChange,
}: {
  value: QuestionnaireBody;
  onChange: (body: QuestionnaireBody) => void;
}) {
  const prefix = useId();
  const question = (index: number, patch: Partial<SurveyQuestion>) =>
    onChange({
      ...value,
      questions: value.questions.map((q, i) =>
        i === index ? { ...q, ...patch } : q,
      ),
    });
  return (
    <div
      className="flex min-w-0 flex-col gap-4"
      data-testid="survey-questionnaire-editor"
    >
      <Label htmlFor={`${prefix}-title`}>Survey title</Label>
      <Input
        id={`${prefix}-title`}
        value={value.title}
        maxLength={200}
        data-testid="survey-template-title"
        onChange={(e) => onChange({ ...value, title: e.target.value })}
      />
      <Label htmlFor={`${prefix}-description`}>Description</Label>
      <Textarea
        id={`${prefix}-description`}
        value={value.description}
        maxLength={2000}
        onChange={(e) => onChange({ ...value, description: e.target.value })}
      />
      {value.questions.map((q, index) => (
        <fieldset
          key={q.id}
          className="flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-base-500 p-4"
        >
          <legend className="px-1 text-sm font-medium">
            Question {index + 1}
          </legend>
          <Label htmlFor={`${prefix}-${q.id}`}>Question text</Label>
          <Input
            id={`${prefix}-${q.id}`}
            value={q.label}
            maxLength={500}
            onChange={(e) => question(index, { label: e.target.value })}
            data-testid={`survey-editor-question-${index}`}
          />
          <Label htmlFor={`${prefix}-${q.id}-description`}>Help text</Label>
          <Textarea
            id={`${prefix}-${q.id}-description`}
            value={q.description}
            maxLength={2000}
            onChange={(e) => question(index, { description: e.target.value })}
          />
          <SurveySelect
            label="Question type"
            value={q.type}
            options={TYPES}
            onChange={(type) =>
              question(index, {
                type: type as SurveyQuestion['type'],
                options: type.includes('choice')
                  ? (q.options ?? [{ id: crypto.randomUUID(), label: '' }])
                  : undefined,
              })
            }
          />
          <SurveyToggle
            label="Required"
            checked={q.required}
            onChange={(required) => question(index, { required })}
          />
          {q.type.includes('choice') && (
            <div className="flex flex-col gap-2">
              {q.options?.map((o, oi) => (
                <div key={o.id} className="flex gap-2">
                  <Input
                    aria-label={`Option ${oi + 1}`}
                    value={o.label}
                    maxLength={200}
                    onChange={(e) =>
                      question(index, {
                        options: q.options?.map((item) =>
                          item.id === o.id
                            ? { ...item, label: e.target.value }
                            : item,
                        ),
                      })
                    }
                  />
                  <SecondaryButton
                    type="button"
                    onClick={() =>
                      question(index, {
                        options: q.options?.filter((item) => item.id !== o.id),
                      })
                    }
                  >
                    Remove option
                  </SecondaryButton>
                </div>
              ))}
              <SecondaryButton
                type="button"
                className="self-start"
                disabled={(q.options?.length ?? 0) >= 50}
                onClick={() =>
                  question(index, {
                    options: [
                      ...(q.options ?? []),
                      { id: crypto.randomUUID(), label: '' },
                    ],
                  })
                }
              >
                Add option
              </SecondaryButton>
            </div>
          )}
          <p className="text-xs text-muted-foreground">
            Wording corrections keep this question's identity. For a different
            meaning, replace the question so incompatible answers stay separate.
          </p>
          <div className="flex flex-wrap gap-2">
            <SecondaryButton
              type="button"
              onClick={() =>
                question(index, {
                  id: crypto.randomUUID(),
                  options: q.options?.map((o) => ({
                    ...o,
                    id: crypto.randomUUID(),
                  })),
                })
              }
            >
              Replace question identity
            </SecondaryButton>
            <SecondaryButton
              type="button"
              disabled={value.questions.length === 1}
              onClick={() =>
                onChange({
                  ...value,
                  questions: value.questions.filter((_, i) => i !== index),
                })
              }
            >
              Remove question
            </SecondaryButton>
          </div>
        </fieldset>
      ))}
      <SecondaryButton
        type="button"
        className="self-start"
        disabled={value.questions.length >= 50}
        onClick={() =>
          onChange({
            ...value,
            questions: [...value.questions, emptyQuestionnaire().questions[0]],
          })
        }
        data-testid="survey-add-question"
      >
        Add question
      </SecondaryButton>
    </div>
  );
}
