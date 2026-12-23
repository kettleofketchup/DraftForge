// @vitest-environment jsdom
import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it } from 'vitest';
import type { OrganizationType } from '~/components/organization/schemas';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { useSurveyAccess } from '../access';
const org = {
  pk: 7,
  members_viewer_pk: 11,
  owner_id: 99,
  admin_ids: [],
  staff_ids: [],
} as unknown as OrganizationType;
beforeEach(() =>
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    hasHydrated: true,
    currentUserStatus: 'resolved',
  }),
);
afterEach(cleanup);
it('hides management content while account verification is pending', () => {
  useUserStore.setState({ currentUserStatus: 'loading' });
  expect(
    renderHook(() => useSurveyAccess({ ...org, owner_id: 11 })).result.current,
  ).toMatchObject({ canRead: false, canManage: false });
});
it('grants results but not mutations to org staff', () => {
  expect(
    renderHook(() => useSurveyAccess({ ...org, staff_ids: [11] })).result
      .current,
  ).toMatchObject({ canRead: true, canManage: false });
});
it('denies host/helper-only and mismatched viewer payloads', () => {
  expect(renderHook(() => useSurveyAccess(org)).result.current).toMatchObject({
    canRead: false,
    canManage: false,
  });
  expect(
    renderHook(() =>
      useSurveyAccess({ ...org, owner_id: 11, members_viewer_pk: 22 }),
    ).result.current.canManage,
  ).toBe(false);
});
it('denies a cached other-org payload even when the viewer administers it', () => {
  expect(
    renderHook(() => useSurveyAccess({ ...org, owner_id: 11 }, 8)).result
      .current,
  ).toMatchObject({ canRead: false, canManage: false });
});
