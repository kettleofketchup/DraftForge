import { SignupAdmissionError } from '~/components/api/eventsAPI';
import type { DotaProfileData } from '~/components/user';
import { extractApiError, extractApiErrorCode } from '~/lib/apiError';
import {
  FRIEND_ID_NOT_FOUND_CODE,
  type EligibilityReason,
  type EventType,
} from '../schemas';
import { signupSuccessMessage } from '../unmetRequirements';
import { evaluateSignupGap, type SteamGateOptions } from './evaluateSignupGap';

export type SignupIntent = 'rsvp' | 'tentative';

export type FastPathSignupDeps = {
  event: EventType;
  intent: SignupIntent;
  profile: DotaProfileData | null | undefined;
  steamGate: SteamGateOptions;
  signup: (body: {
    intent: SignupIntent;
    profile: Record<string, unknown>;
  }) => Promise<
    { status?: string; eligibility_reasons?: EligibilityReason[] } | undefined
  >;
  refetchProfile: () => Promise<{ data?: DotaProfileData | null }>;
  openModal: (intent: SignupIntent) => void;
  showFeedback?: (
    mode: 'refused' | 'pending',
    reasons: EligibilityReason[],
  ) => void;
  toastSuccess: (message: string) => void;
  toastError: (message: string) => void;
};

/**
 * Sign up without the modal when the profile has nothing missing; open the
 * modal when something is missing, or when the server refuses the stored
 * Friend ID or reports a gap the cached profile did not show. Other refusals
 * and pending-approval holds go to ``showFeedback``.
 */
export async function fastPathSignup({
  event,
  intent,
  profile,
  steamGate,
  signup,
  refetchProfile,
  openModal,
  showFeedback,
  toastSuccess,
  toastError,
}: FastPathSignupDeps): Promise<void> {
  if (evaluateSignupGap(event, profile, steamGate) !== 'complete') {
    openModal(intent);
    return;
  }
  try {
    const created = await signup({ intent, profile: {} });
    const held = created?.eligibility_reasons ?? [];
    if (showFeedback && created?.status === 'pending_approval' && held.length) {
      showFeedback('pending', held);
      return;
    }
    toastSuccess(signupSuccessMessage(intent, created?.status));
  } catch (err) {
    if (extractApiErrorCode(err).code === FRIEND_ID_NOT_FOUND_CODE) {
      openModal(intent);
      return;
    }
    if (showFeedback && err instanceof SignupAdmissionError) {
      showFeedback('refused', err.reasons);
      return;
    }
    const refreshed = await refetchProfile();
    if (evaluateSignupGap(event, refreshed.data, steamGate) !== 'complete') {
      openModal(intent);
      return;
    }
    toastError(
      extractApiError(err) ||
        (intent === 'rsvp' ? 'Failed to sign up' : 'Failed to mark tentative'),
    );
  }
}
