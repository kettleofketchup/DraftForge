import { useQuery } from '@tanstack/react-query';
import { Clock } from 'lucide-react';
import { getEventEligibility } from '~/components/api/api';
import type { EligibilityIntent } from '~/components/api/eventsAPI';
import { formatRelative } from '~/components/discord/timestamps';
import { useUserStore } from '~/store/userStore';
import { EventState, type EligibilityReason } from './schemas';

const QUERY_STATES: readonly string[] = [
  EventState.UPCOMING,
  EventState.SIGNUPS_OPEN,
];

export const signupWindowKeys = {
  eligibility: (
    eventId: number,
    viewerPk: number | null,
    state: string,
    intent: EligibilityIntent = 'main',
  ) => ['event-eligibility', eventId, viewerPk, state, intent] as const,
};

/** The member's own future opening time from a WAIT_UNTIL fix, if any. */
export function ownSignupOpening(
  reasons: readonly EligibilityReason[],
  now: Date = new Date(),
): Date | null {
  const times = reasons
    .flatMap((reason) => reason.fixes)
    .filter((fix) => fix.kind === 'wait_until' && fix.available_at)
    .map((fix) => new Date(fix.available_at as string))
    .filter((at) => !Number.isNaN(at.getTime()) && at > now);
  if (!times.length) return null;
  return new Date(Math.max(...times.map((at) => at.getTime())));
}

interface WindowedEvent {
  id: number;
  state: string;
  staff_signup_lead_minutes?: number | null;
  contributor_signup_lead_minutes?: number | null;
}

/** Rank windows are set; without them every member shares one opening. */
export function hasRankWindows(event: WindowedEvent): boolean {
  return (
    (event.staff_signup_lead_minutes ?? 0) > 0 ||
    (event.contributor_signup_lead_minutes ?? 0) > 0
  );
}

export function useOwnSignupOpening(
  event: WindowedEvent | undefined,
): Date | null {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const eventId = event?.id ?? 0;
  const state = event?.state ?? '';
  const enabled =
    !!event &&
    viewerPk !== null &&
    QUERY_STATES.includes(state) &&
    hasRankWindows(event);
  const { data } = useQuery({
    queryKey: signupWindowKeys.eligibility(eventId, viewerPk, state),
    queryFn: () => getEventEligibility(eventId, 'main'),
    enabled,
    staleTime: 30 * 1000,
  });
  if (!enabled || !data) return null;
  return ownSignupOpening(data.reasons);
}

export function SignupWindowNotice({
  opensAt,
  now = new Date(),
}: {
  opensAt: Date | null;
  now?: Date;
}) {
  if (!opensAt || opensAt <= now) return null;
  return (
    <span
      className="inline-flex items-center gap-1.5 text-sm text-muted-foreground"
      data-testid="signup-window-notice"
      title={opensAt.toLocaleString()}
    >
      <Clock className="size-4 text-primary" aria-hidden />
      Sign-ups open for you {formatRelative(opensAt, now, 'en')}
    </span>
  );
}
