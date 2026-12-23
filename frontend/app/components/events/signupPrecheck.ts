import type { EligibilityReason, EventEligibility } from './schemas';

/** Rules the signup form itself collects (Friend ID, rank, screenshots). */
const FORM_COLLECTED = new Set([
  'steam_id_missing',
  'steam_account_not_found',
  'dota_rank_undeclared',
  'rank_screenshot_missing',
  'battlecup_screenshot_missing',
]);

function missingFields(reason: EligibilityReason): string[] | null {
  const missing = reason.params.missing;
  return Array.isArray(missing) &&
    missing.every((item) => typeof item === 'string')
    ? missing
    : null;
}

/** Whether submitting the signup form can satisfy this reason. */
export function formCanFix(reason: EligibilityReason): boolean {
  if (FORM_COLLECTED.has(reason.code)) return true;
  if (reason.code === 'profile_incomplete') {
    const missing = missingFields(reason);
    return !!missing?.length && missing.every((field) => field === 'steam_id');
  }
  return false;
}

/** The pre-check refuses the signup for a reason the form can't fix, so the
 *  member sees the reasons instead of a form that would be refused. */
export function precheckRefuses(eligibility: EventEligibility): boolean {
  return (
    !eligibility.admissible &&
    eligibility.reasons.some((reason) => !formCanFix(reason))
  );
}
