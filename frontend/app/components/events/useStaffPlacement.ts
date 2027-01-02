import { useCallback, useMemo } from 'react';

import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import {
  EventState,
  type EventSignupType,
  type SignupCloseMode,
} from '~/components/events/schemas';
import type { AdminAddVars } from '~/hooks/useEvent';
import {
  useOverridePromise,
  type OverridePromiseDialogProps,
} from './useOverridePromise';

// Mirrors staff_placement_states in backend/events/signups/placement.py.
export function staffCanPlace(
  state: string,
  closeMode: SignupCloseMode = 'roll_call',
): boolean {
  return (
    state === EventState.SIGNUPS_OPEN ||
    state === EventState.ROLL_CALL ||
    (state === EventState.IN_PROGRESS && closeMode === 'end')
  );
}

export const PLACEMENT_CANCELLED = 'Not added: the override was cancelled.';

export interface StaffPlacement {
  /** Resolves once the member is added, after any override confirmation; rejects on cancel or failure. */
  place: (userId: number, reason?: string) => Promise<EventSignupType>;
  dialogProps: OverridePromiseDialogProps;
}

type AddRequest = { userId: number };

const addSubject = (): string => 'adding this member';

/** Staff add-to-event with the #585 override retry for the eligibility rules it overrides. */
export function useStaffPlacement(
  adminAdd: (vars: AdminAddVars) => Promise<EventSignupType>,
): StaffPlacement {
  const send = useCallback(
    ({
      userId,
      reason,
      acknowledged_codes,
    }: AddRequest & OverrideAcknowledgement) =>
      adminAdd({
        userId,
        ...(reason ? { reason } : {}),
        ...(acknowledged_codes.length ? { acknowledged_codes } : {}),
      }),
    [adminAdd],
  );

  const { run, dialogProps } = useOverridePromise<AddRequest, EventSignupType>(
    send,
    addSubject,
    { cancelledMessage: PLACEMENT_CANCELLED },
  );

  const place = useCallback(
    (userId: number, reason?: string) => run({ userId }, reason),
    [run],
  );

  return useMemo(() => ({ place, dialogProps }), [place, dialogProps]);
}
