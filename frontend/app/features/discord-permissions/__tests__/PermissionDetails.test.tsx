// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import fixture from '../../../../../backend/discordbot/tests/permission_checks_fixture.json';
import { PermissionDetails } from '../PermissionDetails';
import type { PermissionCheckResult } from '../schemas';

afterEach(cleanup);

it('names DF roles and listed channels from the blocker', () => {
  const result = {
    ...fixture.checks[0],
    key: 'category-900000000000000003',
    action: 'category_manage',
    status: 'missing_permissions',
    blockers: [
      {
        code: 'role_above_bot',
        detail: null,
        role_id: '900000000000000002',
        missing: [],
        role_name: 'DF Staff',
        bot_role_name: 'Bots',
        channels: [],
      },
      {
        code: 'manage_permissions_requires_overwrite',
        detail: '25 channels',
        role_id: null,
        missing: ['MANAGE_ROLES'],
        role_name: null,
        bot_role_name: null,
        channels: ['Team 1 Voice', 'Team 2 Voice'],
      },
    ],
  } as PermissionCheckResult;
  render(<PermissionDetails result={result} operationLabel="Category" />);
  expect(
    screen.getByText(/Drag Bots above DF Staff in Server Settings/),
  ).toBeTruthy();
  expect(screen.getByText(/\(DF Staff\)/)).toBeTruthy();
  expect(screen.queryByText(/Role 900000000000000002/)).toBeNull();
  expect(
    screen.getByText('Channels: Team 1 Voice, Team 2 Voice (25 channels)'),
  ).toBeTruthy();
});
