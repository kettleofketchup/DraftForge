import type { DotaProfileData } from '~/components/user';
import { extractApiError, extractApiErrorCode } from '~/lib/apiError';
import { FRIEND_ID_NOT_FOUND_CODE, type EventType } from '../schemas';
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
  }) => Promise<{ status?: string } | undefined>;
  refetchProfile: () => Promise<{ data?: DotaProfileData | null }>;
  openModal: (intent: SignupIntent) => void;
  toastSuccess: (message: string) => void;
  toastError: (message: string) => void;
};

/**
 * Sign up without the modal when the profile has nothing missing; open the
 * modal when something is missing, or when the server refuses the stored
 * Friend ID or reports a gap the cached profile did not show.
 */
export async function fastPathSignup({
  event,
  intent,
  profile,
  steamGate,
  signup,
  refetchProfile,
  openModal,
  toastSuccess,
  toastError,
}: FastPathSignupDeps): Promise<void> {
  if (evaluateSignupGap(event, profile, steamGate) !== 'complete') {
    openModal(intent);
    return;
  }
  try {
    const created = await signup({ intent, profile: {} });
    toastSuccess(signupSuccessMessage(intent, created?.status));
  } catch (err) {
    if (extractApiErrorCode(err).code === FRIEND_ID_NOT_FOUND_CODE) {
      openModal(intent);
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
