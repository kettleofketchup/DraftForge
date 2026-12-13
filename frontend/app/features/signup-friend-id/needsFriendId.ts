import type { EventSignupType } from '~/components/events/schemas';

/** A held signup whose only fix for this reason is a Friend ID. */
export function needsFriendId(
  signup: Pick<EventSignupType, 'status' | 'unmet_requirements'>,
  autoApprove: boolean,
): boolean {
  const held =
    signup.status === 'pending_approval' ||
    (!autoApprove && signup.status === 'rsvp');
  return held && (signup.unmet_requirements ?? []).includes('steam_id_missing');
}
