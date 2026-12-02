// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { UserList } from '../UserList';

vi.mock('../VirtualizedUserGrid', () => ({
  VirtualizedUserGrid: () => null,
}));

afterEach(cleanup);

const users = Array.from(
  { length: 6 },
  (_, index) =>
    ({ pk: index + 1, username: `member_${index + 1}` }) as UserType,
);

it('exposes a stable test id on the member search box', () => {
  render(
    <UserList
      users={users}
      showSearch
      searchPlaceholder="Search members..."
      searchTestId="org-member-search"
    />,
  );
  expect(
    screen.getByTestId('org-member-search').getAttribute('aria-label'),
  ).toBe('Search members...');
});
