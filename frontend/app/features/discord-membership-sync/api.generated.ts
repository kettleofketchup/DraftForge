// GENERATED FILE - DO NOT EDIT.
// Source: backend/org/discord_sync/schemas.py
// Regenerate with: just py::gen-discord-membership-sync-api
import { z } from 'zod';

export const MembershipSyncPatchSchema = z
  .object({
    enabled: z.boolean(),
    expected_generation: z.number().int().gte(0),
  })
  .strict();
export type MembershipSyncPatch = z.infer<typeof MembershipSyncPatchSchema>;

export const MembershipSyncReconcileSchema = z
  .object({ expected_generation: z.number().int().gte(0) })
  .strict();
export type MembershipSyncReconcile = z.infer<
  typeof MembershipSyncReconcileSchema
>;

export const MembershipSyncSummarySchema = z
  .object({
    added: z.number().int().gte(0),
    reactivated: z.number().int().gte(0),
    deactivated: z.number().int().gte(0),
    protected: z.number().int().gte(0),
    unlinked_unchanged: z.number().int().gte(0),
    failed: z.number().int().gte(0),
  })
  .strict();
export type MembershipSyncSummary = z.infer<typeof MembershipSyncSummarySchema>;

export const MembershipSyncStatusSchema = z
  .object({
    enabled: z.boolean(),
    generation: z.number().int().gte(0),
    guild_id: z.union([z.string(), z.null()]),
    state: z.enum([
      'disabled',
      'pending',
      'queued',
      'syncing',
      'healthy',
      'degraded',
      'blocked',
    ]),
    reason: z.union([
      z.enum([
        'bot_unavailable',
        'members_intent_required',
        'missing_access',
        'rate_limited',
        'fetch_failed',
        'invalid_roster',
        'repair_incomplete',
        'source_stale',
        'worker_stale',
      ]),
      z.null(),
    ]),
    last_attempt_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    last_success_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    next_reconcile_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    manual_reconcile_available_at: z.union([
      z.string().datetime({ offset: true }),
      z.null(),
    ]),
    summary: MembershipSyncSummarySchema,
    run_id: z.union([z.string().uuid(), z.null()]),
  })
  .strict();
export type MembershipSyncStatus = z.infer<typeof MembershipSyncStatusSchema>;

export const DiscordMembershipSyncApiSchema = z
  .object({
    status: MembershipSyncStatusSchema,
    patch: MembershipSyncPatchSchema,
    reconcile: MembershipSyncReconcileSchema,
  })
  .strict();
export type DiscordMembershipSyncApi = z.infer<
  typeof DiscordMembershipSyncApiSchema
>;
