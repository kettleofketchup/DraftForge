import type { Control } from 'react-hook-form';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import { Textarea } from '~/components/ui/textarea';
import type { DraftRequest, SurveyQuestion as Question } from '../schemas';

export function SurveyQuestion({
  question,
  control,
}: {
  question: Question;
  control: Control<Pick<DraftRequest, 'answers'>>;
}) {
  return (
    <FormField
      control={control}
      name={`answers.${question.id}`}
      render={({ field }) => (
        <FormItem className="flex flex-col gap-2">
          <FormLabel>
            {question.label}
            {question.required ? ' *' : ''}
          </FormLabel>
          {question.description && (
            <FormDescription>{question.description}</FormDescription>
          )}
          {question.type === 'short_text' || question.type === 'long_text' ? (
            <FormControl>
              {question.type === 'short_text' ? (
                <Input
                  {...field}
                  value={typeof field.value === 'string' ? field.value : ''}
                  onChange={(event) =>
                    field.onChange(event.target.value || undefined)
                  }
                  data-testid={`survey-question-${question.id}`}
                />
              ) : (
                <Textarea
                  {...field}
                  value={typeof field.value === 'string' ? field.value : ''}
                  onChange={(event) =>
                    field.onChange(event.target.value || undefined)
                  }
                  data-testid={`survey-question-${question.id}`}
                />
              )}
            </FormControl>
          ) : question.type === 'multiple_choice' ? (
            <FormControl>
              <div
                role="group"
                aria-label={question.label}
                aria-required={question.required}
                tabIndex={-1}
                data-testid={`survey-question-${question.id}`}
              >
                {question.options?.map((option) => (
                  <div
                    key={option.id}
                    className="flex min-h-11 items-center gap-2"
                  >
                    <Input
                      type="checkbox"
                      className="size-5"
                      id={`${question.id}-${option.id}`}
                      checked={
                        Array.isArray(field.value) &&
                        field.value.includes(option.id)
                      }
                      onChange={(event) => {
                        const checked = event.target.checked;
                        const values = Array.isArray(field.value)
                          ? field.value
                          : [];
                        field.onChange(
                          checked
                            ? [...values, option.id]
                            : values.filter((id) => id !== option.id),
                        );
                      }}
                      data-testid={`survey-option-${question.id}-${option.id}`}
                    />
                    <Label htmlFor={`${question.id}-${option.id}`}>
                      {option.label}
                    </Label>
                  </div>
                ))}
              </div>
            </FormControl>
          ) : (
            <FormControl>
              <RadioGroup
                aria-label={question.label}
                aria-required={question.required}
                value={field.value === undefined ? '' : String(field.value)}
                onValueChange={(value) =>
                  field.onChange(
                    question.type === 'rating' ? Number(value) : value,
                  )
                }
                data-testid={`survey-question-${question.id}`}
              >
                {(question.type === 'rating'
                  ? [1, 2, 3, 4, 5].map((n) => ({
                      id: String(n),
                      label: String(n),
                    }))
                  : (question.options ?? [])
                ).map((option) => (
                  <div
                    key={option.id}
                    className="flex min-h-11 items-center gap-2"
                  >
                    <RadioGroupItem
                      id={`${question.id}-${option.id}`}
                      value={option.id}
                      data-testid={`survey-option-${question.id}-${option.id}`}
                    />
                    <Label htmlFor={`${question.id}-${option.id}`}>
                      {option.label}
                    </Label>
                  </div>
                ))}
              </RadioGroup>
            </FormControl>
          )}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}
