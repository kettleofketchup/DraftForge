import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useState } from 'react';
import { getEventEligibility } from '~/components/api/api';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import type { SignupIntent } from './EventSignupModal/fastPathSignup';
import type { EventEligibility } from './schemas';
import { signupWindowKeys } from './SignupWindowNotice';

const log = getLogger('SignupPrecheck');

/** Fresh eligibility for a signup click; null when it can't be read, so the
 *  signup falls back to the server's decision. */
export function useSignupPrecheck(
  event: { id: number; state: string } | undefined,
) {
  const queryClient = useQueryClient();
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const [eligibility, setEligibility] = useState<EventEligibility | null>(null);
  const [checking, setChecking] = useState(false);
  const eventId = event?.id;
  const state = event?.state ?? '';

  const precheck = useCallback(
    async (intent: SignupIntent): Promise<EventEligibility | null> => {
      if (eventId == null) return null;
      const wire = intent === 'rsvp' ? 'main' : 'maybe';
      setChecking(true);
      try {
        const data = await queryClient.fetchQuery({
          queryKey: signupWindowKeys.eligibility(
            eventId,
            viewerPk,
            state,
            wire,
          ),
          queryFn: () => getEventEligibility(eventId, wire),
          staleTime: 0,
          retry: false,
        });
        setEligibility(data);
        return data;
      } catch (err) {
        log.warn('Signup pre-check failed; the signup request decides', err);
        setEligibility(null);
        return null;
      } finally {
        setChecking(false);
      }
    },
    [eventId, queryClient, state, viewerPk],
  );

  return { precheck, eligibility, checking };
}
