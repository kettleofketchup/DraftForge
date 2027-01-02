import { MmrCapViolationOutSchema, type MmrCapViolationOut } from './schemas';

/** Resolves a member's display name from data already on screen. */
export type MmrCapNameOf = (userId: number) => string | null;

/** The `mmr_cap` object of a cap refusal; null for any other error or a malformed payload. */
export function extractMmrCap(err: unknown): MmrCapViolationOut | null {
  const data = (err as { response?: { data?: unknown } } | null)?.response
    ?.data;
  if (!data || typeof data !== 'object' || !('mmr_cap' in data)) return null;
  const parsed = MmrCapViolationOutSchema.safeParse(data.mmr_cap);
  return parsed.success ? parsed.data : null;
}

export function mmrCapErrorMessage(
  cap: MmrCapViolationOut,
  nameOf: MmrCapNameOf = () => null,
): string {
  if (cap.cap_kind === 'player_max') {
    const name =
      (cap.member_user_id !== null ? nameOf(cap.member_user_id) : null) ??
      'That player';
    return cap.actual !== null
      ? `${name} has ${cap.actual} MMR; the maximum player MMR is ${cap.limit}.`
      : `${name} is above the maximum player MMR of ${cap.limit}.`;
  }
  return cap.actual !== null
    ? `Team MMR would be ${cap.actual}, over the cap of ${cap.limit} by ${cap.actual - cap.limit}.`
    : `This would put the team over its MMR total cap of ${cap.limit}.`;
}
