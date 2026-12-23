// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { setViewportWidth } from '~/components/ui/data-table/__tests__/viewport';
import { SurveyCountList } from '../components/SurveyCounts';
import { SurveyResponseTable } from '../components/SurveyResponseTable';
import { invitation, questionIds, revisionId } from './fixtures';
let restoreViewport: (() => void) | undefined;
afterEach(() => {
  cleanup();
  restoreViewport?.();
  restoreViewport = undefined;
});
it('keeps UUID and full answers in a wrapping main cell at phone width', () => {
  restoreViewport = setViewportWidth(375);
  const id = '80000000-0000-4000-8000-000000000001';
  render(
    <SurveyResponseTable
      responses={[
        {
          response_id: id,
          revision_id: revisionId,
          questionnaire: invitation().questionnaire,
          answers: { [questionIds[0]]: 'x'.repeat(400) },
          event_name: 'Event',
          template_title: 'Feedback',
        },
      ]}
    />,
  );
  expect(screen.getByText(id)).toHaveClass('wrap-anywhere');
  expect(screen.getByText('x'.repeat(400))).toHaveClass('wrap-anywhere');
  expect(screen.getByTestId('survey-responses-table')).toBeInTheDocument();
  expect(
    screen.getByRole('columnheader', { name: 'Response UUID and answers' }),
  ).toBeInTheDocument();
});
it('keeps distinct options separate even when their labels match', () => {
  render(
    <SurveyCountList
      counts={[
        { id: 'option-a', label: 'Same label', count: 3 },
        { id: 'option-b', label: 'Same label', count: 7 },
      ]}
      testIdPrefix="counts"
    />,
  );
  expect(screen.getByTestId('counts-row-option-a')).toHaveTextContent('3');
  expect(screen.getByTestId('counts-row-option-b')).toHaveTextContent('7');
});
it('shows each count with its share and an empty state', () => {
  render(
    <>
      <SurveyCountList
        counts={[{ id: 'yes', label: 'Yes', count: 3 }]}
        total={4}
        testIdPrefix="counts"
      />
      <SurveyCountList counts={[]} testIdPrefix="none" />
      <SurveyResponseTable responses={[]} />
    </>,
  );
  expect(screen.getByTestId('counts-row-yes')).toHaveTextContent('3(75%)');
  expect(screen.getByRole('progressbar', { name: 'Yes: 75%' })).toBeVisible();
  expect(screen.getByTestId('none-empty')).toHaveTextContent('None yet.');
  expect(
    screen.getByText('No responses for this revision on this page.'),
  ).toBeInTheDocument();
});
