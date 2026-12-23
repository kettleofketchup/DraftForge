import { DraftRequestSchema, type QuestionnaireBody } from './api.generated';
export * from './api.generated';

export function answerSchema(body: QuestionnaireBody, partial = false) {
  return DraftRequestSchema.pick({ answers: true }).superRefine(
    ({ answers }, ctx) => {
      const questionIds = new Set(body.questions.map((q) => q.id));
      for (const id of Object.keys(answers)) {
        if (!questionIds.has(id))
          ctx.addIssue({
            code: 'custom',
            path: ['answers', id],
            message: 'This question is no longer available.',
          });
      }
      for (const question of body.questions) {
        const value = answers[question.id];
        const issue = (message: string) =>
          ctx.addIssue({
            code: 'custom',
            path: ['answers', question.id],
            message,
          });
        if (value === undefined) {
          if (question.required && !partial)
            issue('This question is required.');
          continue;
        }
        if (question.type === 'short_text' || question.type === 'long_text') {
          const limit = question.type === 'short_text' ? 500 : 10000;
          if (typeof value !== 'string' || [...value].length > limit)
            issue(`Use at most ${limit} characters.`);
          else if (question.required && !partial && !value.trim())
            issue('This question is required.');
        } else if (question.type === 'rating') {
          if (
            typeof value !== 'number' ||
            !Number.isInteger(value) ||
            value < 1 ||
            value > 5
          )
            issue('Choose a rating from 1 to 5.');
        } else {
          const options = new Set(question.options?.map((option) => option.id));
          if (question.type === 'single_choice') {
            if (typeof value !== 'string' || !options.has(value))
              issue('Choose an available option.');
          } else if (
            !Array.isArray(value) ||
            new Set(value).size !== value.length ||
            value.some((id) => !options.has(id))
          )
            issue('Choose available options without duplicates.');
          else if (question.required && !partial && value.length === 0)
            issue('This question is required.');
        }
      }
    },
  );
}
