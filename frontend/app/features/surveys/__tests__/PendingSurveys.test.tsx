// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { PendingSurveys } from '../components/PendingSurveys';
import { invitation, invitationId } from './fixtures';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get } }));
let qc: QueryClient;
beforeEach(() => {
  vi.resetAllMocks();
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
});
afterEach(() => {
  cleanup();
  qc?.clear();
});
function mount() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PendingSurveys viewerPk={11} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
it('shows a loading state before the private list arrives', () => {
  get.mockReturnValue(new Promise(() => {}));
  mount();
  expect(screen.getByRole('status')).toBeTruthy();
});
it('shows an empty state', async () => {
  get.mockResolvedValue({ data: [] });
  mount();
  await screen.findByText('No pending surveys.');
});
it('shows fetch errors without inventing an empty list', async () => {
  get.mockRejectedValue(new Error('Offline'));
  mount();
  await screen.findByRole('alert');
  expect(screen.queryByText('No pending surveys.')).toBeNull();
});
it('links to a pending survey independently of Discord transport', async () => {
  get.mockResolvedValue({ data: [invitation()] });
  mount();
  expect(
    (await screen.findByTestId(`pending-survey-${invitationId}`)).getAttribute(
      'href',
    ),
  ).toBe(`/surveys/${invitationId}`);
});
