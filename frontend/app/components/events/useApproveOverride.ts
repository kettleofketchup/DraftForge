import { useCallback, useMemo } from 'react';

import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import type { ApproveVars } from '~/hooks/useEvent';
import {
  useOverridePromise,
  type OverridePromiseDialogProps,
} from './useOverridePromise';

export const APPROVE_CANCELLED = 'Not approved: the override was cancelled.';

type ApproveRequest = { id: number; mmr?: number; name?: string };

export interface ApproveOverride {
  /** Resolves after any override confirmation; rejects with OverrideCancelledError on cancel. */
  approve: (request: ApproveRequest, reason?: string) => Promise<unknown>;
  dialogProps: OverridePromiseDialogProps;
}

const subjectOf = ({ name }: ApproveRequest): string =>
  `approving ${name ?? 'this member'}`;

/** Staff approve with the #585 override retry for the seating rules it overrides. */
export function useApproveOverride(
  approveSignup: (vars: ApproveVars) => Promise<unknown>,
): ApproveOverride {
  const send = useCallback(
    ({
      id,
      mmr,
      reason,
      acknowledged_codes,
    }: ApproveRequest & OverrideAcknowledgement) =>
      approveSignup({
        id,
        ...(mmr === undefined ? {} : { mmr }),
        ...(reason ? { reason } : {}),
        ...(acknowledged_codes.length ? { acknowledged_codes } : {}),
      }),
    [approveSignup],
  );

  const { run, dialogProps } = useOverridePromise<ApproveRequest, unknown>(
    send,
    subjectOf,
    { cancelledMessage: APPROVE_CANCELLED },
  );

  return useMemo(() => ({ approve: run, dialogProps }), [run, dialogProps]);
}
