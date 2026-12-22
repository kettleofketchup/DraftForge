import { useCallback, useMemo } from 'react';

import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import {
  EventState,
  type EventSignupType,
  type SignupCloseMode,
} from '~/components/events/schemas';
import type { AdminAddVars } from '~/hooks/useEvent';
import { getLogger } from '~/lib/logger';
import {
  useOverrideRetry,
  type OverrideDialogBinding,
} from './useOverrideRetry';

const log = getLogger('events.staffPlacement');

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

type PlacementContext = {
  userId: number;
  reason?: string;
  resolve: (signup: EventSignupType) => void;
  reject: (err: unknown) => void;
};

export interface StaffPlacement {
  /** Resolves once the member is added, after any override confirmation; rejects on cancel or failure. */
  place: (userId: number, reason?: string) => Promise<EventSignupType>;
  dialogProps: OverrideDialogBinding & {
    defaultReason: string;
    subject?: string;
  };
}

/** Staff add-to-event with the #585 override retry for the eligibility rules it overrides. */
export function useStaffPlacement(
  adminAdd: (vars: AdminAddVars) => Promise<EventSignupType>,
): StaffPlacement {
  const action = useCallback(
    (ack: OverrideAcknowledgement, ctx: PlacementContext) => {
      const reason = ack.reason ?? ctx.reason;
      return adminAdd({
        userId: ctx.userId,
        ...(reason ? { reason } : {}),
        ...(ack.acknowledged_codes.length
          ? { acknowledged_codes: ack.acknowledged_codes }
          : {}),
      });
    },
    [adminAdd],
  );

  const { run, dialogProps, context } = useOverrideRetry(action, {
    onSuccess: (signup, ctx) => ctx.resolve(signup),
    onError: (err, ctx) => ctx.reject(err),
  });

  const place = useCallback(
    (userId: number, reason?: string) =>
      new Promise<EventSignupType>((resolve, reject) => {
        void run({
          userId,
          ...(reason ? { reason } : {}),
          resolve,
          reject,
        });
      }),
    [run],
  );

  const { onOpenChange, submitting } = dialogProps;
  const closeDialog = useCallback(
    (open: boolean) => {
      // The confirmed request may still add the member; let it settle.
      if (!open && submitting) return;
      if (!open && context) {
        log.info('Staff placement override cancelled', {
          userId: context.userId,
        });
        context.reject(new Error(PLACEMENT_CANCELLED));
      }
      onOpenChange(open);
    },
    [context, onOpenChange, submitting],
  );

  return useMemo(
    () => ({
      place,
      dialogProps: {
        ...dialogProps,
        onOpenChange: closeDialog,
        defaultReason: context?.reason ?? '',
        subject: context ? 'adding this member' : undefined,
      },
    }),
    [place, dialogProps, closeDialog, context],
  );
}
