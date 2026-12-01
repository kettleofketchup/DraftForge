// GENERATED FILE - DO NOT EDIT.
// Source: backend/org/api_connections/consent_types.py
// Regenerate with: just py::gen-org-consent-types
import { z } from 'zod';

export const CapabilityConsentStateSchema = z
  .object({
    state: z.enum(['granted', 'pending', 'none', 'expired', 'revoked']),
    granted_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    expires_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    reason: z.union([
      z.enum([
        'origin_changed',
        'credential_changed',
        'key_rotated',
        'key_revoked',
        'expired',
        'origin_blocked',
        'adoption_changed',
        'deployment_origin_changed',
        'withdrawn',
        'superseded',
      ]),
      z.null(),
    ]),
    source: z.union([z.enum(['destination', 'operator_attested']), z.null()]),
  })
  .strict();
export type CapabilityConsentState = z.infer<
  typeof CapabilityConsentStateSchema
>;

export const ConsentCapabilitiesSchema = z
  .object({
    mmr_pull: CapabilityConsentStateSchema,
    mmr_push: CapabilityConsentStateSchema,
    promotion_push: CapabilityConsentStateSchema,
  })
  .strict();
export type ConsentCapabilities = z.infer<typeof ConsentCapabilitiesSchema>;

export const ConsentChallengeRequestSchema = z
  .object({
    config_version: z.number().int().gte(1),
    capabilities: z
      .array(z.enum(['mmr_pull', 'mmr_push', 'promotion_push']))
      .min(1)
      .max(3),
  })
  .strict();
export type ConsentChallengeRequest = z.infer<
  typeof ConsentChallengeRequestSchema
>;

export const ConsentChallengeStateSchema = z
  .object({
    state: z.enum([
      'queued',
      'sending',
      'delivered',
      'undelivered',
      'unknown_connection',
      'opted_out',
      'consumed',
      'expired',
      'exhausted',
    ]),
    capabilities: z.array(z.enum(['mmr_pull', 'mmr_push', 'promotion_push'])),
    sent_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    expires_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    delivery_reason: z.union([z.string(), z.null()]),
    next_allowed_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  })
  .strict();
export type ConsentChallengeState = z.infer<typeof ConsentChallengeStateSchema>;

export const ConsentHelloSchema = z
  .object({
    type: z.literal('draftforge.consent'),
    version: z.literal(1),
    challenge: z.string().regex(new RegExp('^dfc_[A-Za-z0-9_-]{43}$')),
    connection_ref: z.string().regex(new RegExp('^dfconn_[0-9a-f]{16}$')),
    capabilities: z
      .array(z.enum(['mmr_pull', 'mmr_push', 'promotion_push']))
      .min(1)
      .max(3),
  })
  .strict();
export type ConsentHello = z.infer<typeof ConsentHelloSchema>;

export const ConsentStateSchema = z
  .object({
    connection_ref: z.string(),
    origin: z.union([z.string(), z.null()]),
    capabilities: ConsentCapabilitiesSchema,
    challenge: z.union([ConsentChallengeStateSchema, z.null()]),
    callback_path: z.string(),
    challenge_path: z.string(),
  })
  .strict();
export type ConsentState = z.infer<typeof ConsentStateSchema>;

export const ConsentWithdrawSchema = z
  .object({
    type: z.literal('draftforge.consent_withdraw'),
    version: z.literal(1),
    capabilities: z
      .array(z.enum(['mmr_pull', 'mmr_push', 'promotion_push']))
      .min(1)
      .max(3),
  })
  .strict();
export type ConsentWithdraw = z.infer<typeof ConsentWithdrawSchema>;

export const ConsentWireModelsSchema = z.object({
  state: ConsentStateSchema,
  challenge_request: ConsentChallengeRequestSchema,
  hello: ConsentHelloSchema,
  withdraw: ConsentWithdrawSchema,
});
export type ConsentWireModels = z.infer<typeof ConsentWireModelsSchema>;
