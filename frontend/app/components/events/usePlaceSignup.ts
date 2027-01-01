import { useCallback, useMemo } from 'react';

import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import type { EventSignupType } from '~/components/events/schemas';
import type { PlaceSignupVars } from '~/hooks/useEvent';
import {
  useOverridePromise,
  type OverridePromiseDialogProps,
} from './useOverridePromise';

export const PLACE_CANCELLED = 'Not placed: the override was cancelled.';

export type PlaceTarget = {
  roster_key: string;
  list: 'main' | 'fill' | 'seat';
  seat_id?: number;
  force_main?: boolean;
};

type PlaceSubject = Pick<EventSignupType, 'id'> & { name?: string };

type PlaceRequest = {
  signupId: number;
  name?: string;
  target: PlaceTarget;
};

export interface PlaceSignup {
  /** Resolves with the placed row after any override confirmation; rejects with OverrideCancelledError on cancel. */
  place: (
    signup: PlaceSubject,
    target: PlaceTarget,
    reason?: string,
  ) => Promise<EventSignupType>;
  dialogProps: OverridePromiseDialogProps;
}

const subjectOf = ({ name, target }: PlaceRequest): string =>
  `${target.list === 'seat' ? 'seating' : 'placing'} ${name ?? 'this member'}`;

/** Staff placement through POST /events/signups/<id>/place/ with the override retry. */
export function usePlaceSignup(
  place: (vars: PlaceSignupVars) => Promise<EventSignupType>,
): PlaceSignup {
  const send = useCallback(
    ({
      signupId,
      target,
      acknowledged_codes,
      reason,
    }: PlaceRequest & OverrideAcknowledgement) =>
      place({
        id: signupId,
        body: {
          ...target,
          ...(reason ? { reason } : {}),
          ...(acknowledged_codes.length ? { acknowledged_codes } : {}),
        },
      }),
    [place],
  );

  const { run, dialogProps } = useOverridePromise<
    PlaceRequest,
    EventSignupType
  >(send, subjectOf, { cancelledMessage: PLACE_CANCELLED });

  const placeSignup = useCallback(
    (signup: PlaceSubject, target: PlaceTarget, reason?: string) =>
      run({ signupId: signup.id, name: signup.name, target }, reason),
    [run],
  );

  return useMemo(
    () => ({ place: placeSignup, dialogProps }),
    [placeSignup, dialogProps],
  );
}
