import { z } from 'zod';
import api from '~/components/api/axios';

export const PROOF_METRICS = ['mmr', 'rank_medal', 'battlecup_tier'] as const;
export type ProofMetric = (typeof PROOF_METRICS)[number];

// backend/org/views_profiles.py validate_member_proof
export const ProofStatusSchema = z.object({
  mmr: z.string().nullable(),
  rank_medal: z.string().nullable(),
  battlecup_tier: z.string().nullable(),
});
export type ProofStatus = z.infer<typeof ProofStatusSchema>;

export interface ProofBody {
  metric: ProofMetric;
  valid: boolean;
  event_id?: number;
  screenshot?: string;
}

/** Staff validate or invalidate a member's proof for one metric. */
export async function setMemberProof(
  orgId: number,
  userPk: number,
  body: ProofBody,
): Promise<ProofStatus> {
  const response = await api.post(
    `/organizations/${orgId}/members/${userPk}/proof/`,
    body,
  );
  return ProofStatusSchema.parse(response.data);
}
