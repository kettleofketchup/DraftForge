// GENERATED FILE - DO NOT EDIT.
// Source: backend/events/eligibility_contract/schemas.py
// Regenerate with: just py::gen-signup-eligibility
import { z } from 'zod';

export const EventPresentationSchema = z.object({
  event_id: z.number().int(),
  title: z.string(),
  url: z.string(),
});
export type EventPresentation = z.infer<typeof EventPresentationSchema>;

export const FixActionPayloadSchema = z.object({
  kind: z.string(),
  url: z.union([z.string(), z.null()]),
  label: z.union([z.string(), z.null()]),
  channel_id: z.union([z.string(), z.null()]),
  user_id: z.union([z.number().int(), z.null()]),
  discord_user_id: z.union([z.string(), z.null()]),
  available_at: z.union([z.string().datetime({ offset: true }), z.null()]),
});
export type FixActionPayload = z.infer<typeof FixActionPayloadSchema>;

export const SeveritySchema = z.enum(['block', 'needs_approval']);
export type Severity = z.infer<typeof SeveritySchema>;

export const ReasonPayloadSchema = z.object({
  code: z.string(),
  severity: SeveritySchema,
  rule: z.string(),
  message: z.string(),
  fix: z.union([FixActionPayloadSchema, z.null()]),
  fixes: z.array(FixActionPayloadSchema),
  params: z.record(z.string(), z.any()),
});
export type ReasonPayload = z.infer<typeof ReasonPayloadSchema>;

export const SignupRefusalPayloadSchema = z.object({
  error: z.string(),
  reasons: z.array(ReasonPayloadSchema),
});
export type SignupRefusalPayload = z.infer<typeof SignupRefusalPayloadSchema>;

export const EligibilityApiSchema = z.object({
  reason: ReasonPayloadSchema,
  refusal: SignupRefusalPayloadSchema,
  event: EventPresentationSchema,
});
export type EligibilityApi = z.infer<typeof EligibilityApiSchema>;
