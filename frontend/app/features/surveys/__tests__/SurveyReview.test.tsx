// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { SurveyReview } from '../components/SurveyReview';
import { answerSchema } from '../schemas';
import { invitation, optionId, questionIds } from './fixtures';
afterEach(cleanup);
it('reviews human-readable choice labels, not opaque IDs', () => {
  render(
    <SurveyReview
      invitation={invitation()}
      answers={{ [questionIds[2]]: optionId, [questionIds[3]]: [optionId] }}
      onBack={vi.fn()}
      onConfirm={vi.fn()}
      pending={false}
    />,
  );
  expect(screen.getByText('Teams')).toBeTruthy();
  expect(screen.getByText('Draft')).toBeTruthy();
  expect(screen.queryByText(optionId)).toBeNull();
});
it.each([
  [{}, false],
  [{ [questionIds[0]]: ' ' }, false],
  [{ [questionIds[0]]: 'x'.repeat(501) }, false],
  [{ [questionIds[0]]: 'ok', [questionIds[1]]: 'x'.repeat(10001) }, false],
  [{ [questionIds[0]]: 'ok', [questionIds[2]]: 'unknown' }, false],
  [{ [questionIds[0]]: 'ok', [questionIds[3]]: [optionId, optionId] }, false],
  [{ [questionIds[0]]: 'ok', [questionIds[4]]: 0 }, false],
  [{ [questionIds[0]]: 'ok', [questionIds[4]]: 1.5 }, false],
  [{ [questionIds[0]]: 'ok', [questionIds[4]]: 5 }, true],
])('validates complete answers %j', (answers, valid) => {
  expect(
    answerSchema(invitation().questionnaire).safeParse({ answers }).success,
  ).toBe(valid);
});
it('permits incomplete but not invalid draft answers', () => {
  expect(
    answerSchema(invitation().questionnaire, true).safeParse({ answers: {} })
      .success,
  ).toBe(true);
  expect(
    answerSchema(invitation().questionnaire, true).safeParse({
      answers: { [questionIds[4]]: 6 },
    }).success,
  ).toBe(false);
});
