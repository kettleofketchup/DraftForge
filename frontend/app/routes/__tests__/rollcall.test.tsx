// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { h, renderRollCall, signup } from './rollcallHarness';

afterEach(cleanup);
it('confirms the selected approved row with 1 then Enter', async () => {
  renderRollCall();
  fireEvent.keyDown(window, { key: '1' });
  fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Enter' });
  await waitFor(() =>
    expect(h.actions.confirm.mutateAsync).toHaveBeenCalledExactlyOnceWith({
      id: 101,
    }),
  );
});

it('shows the empty state when every signup is out of range', () => {
  renderRollCall({
    signups: [
      signup(101, 'approved', { placement: 'out_of_range' }),
      signup(102, 'confirmed', { placement: 'out_of_range' }),
    ],
  });
  expect(screen.getByText('No signups to review')).toBeInTheDocument();
  expect(screen.queryByTestId('rollcall-keyboard-legend')).toBeNull();
  expect(screen.queryByTestId('rollcall-row-101')).toBeNull();
  expect(screen.queryByTestId('rollcall-row-102')).toBeNull();
});

it('renders only in-range rows', () => {
  renderRollCall({
    signups: [
      signup(101, 'approved', { placement: 'main' }),
      signup(102, 'approved', { placement: 'out_of_range' }),
      signup(103, 'approved', { placement: 'awaiting_sort' }),
    ],
  });
  expect(screen.getByTestId('rollcall-row-101')).toBeInTheDocument();
  expect(screen.getByTestId('rollcall-row-103')).toBeInTheDocument();
  expect(screen.queryByTestId('rollcall-row-102')).toBeNull();
  expect(screen.getByTestId('rollcall-keyboard-legend')).toBeInTheDocument();
  expect(screen.queryByText('No signups to review')).toBeNull();
});
