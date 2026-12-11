// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, expect, it } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { SurveyAccess } from '../components/SurveyAccess';
afterEach(cleanup);
beforeEach(() =>
  useUserStore.setState({
    hasHydrated: true,
    currentUserStatus: 'resolved',
    currentUser: {} as UserType,
  }),
);
it('offers authentication returning to the same local invitation, without showing private content', () => {
  render(
    <MemoryRouter initialEntries={['/surveys/invitation?from=account']}>
      <SurveyAccess>{() => <p>Private form</p>}</SurveyAccess>
    </MemoryRouter>,
  );
  expect(screen.queryByText('Private form')).toBeNull();
  expect(
    screen.getByTestId('survey-login').closest('[data-sentry-block]'),
  ).toBeTruthy();
  expect(screen.getByTestId('survey-login').getAttribute('href')).toBe(
    '/login/discord/launch/?next=%2Fsurveys%2Finvitation%3Ffrom%3Daccount',
  );
});
it('does not show private content while persisted identity is being verified', () => {
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'loading',
  });
  render(
    <MemoryRouter>
      <SurveyAccess>{() => <p>Private form</p>}</SurveyAccess>
    </MemoryRouter>,
  );
  expect(
    screen.getByRole('status').closest('[data-sentry-block]'),
  ).toBeTruthy();
  expect(screen.queryByText('Private form')).toBeNull();
});
it('remounts private child state when accounts change', () => {
  useUserStore.setState({ currentUser: { pk: 11 } as UserType });
  render(
    <MemoryRouter>
      <SurveyAccess>
        {(viewer) => (
          <input aria-label={`Answer for ${viewer}`} defaultValue="" />
        )}
      </SurveyAccess>
    </MemoryRouter>,
  );
  const input = screen.getByLabelText('Answer for 11') as HTMLInputElement;
  input.value = 'Private';
  act(() => useUserStore.setState({ currentUser: { pk: 22 } as UserType }));
  expect(
    (screen.getByLabelText('Answer for 22') as HTMLInputElement).value,
  ).toBe('');
});
