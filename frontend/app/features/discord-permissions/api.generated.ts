// GENERATED FILE - DO NOT EDIT.
// Source: backend/discordbot/permissions/schemas.py
// Regenerate with: just py::gen-discord-permissions-api
import { z } from 'zod';

export const ActionKindSchema = z.enum([
  'signup_create',
  'signup_fallback',
  'announcement',
  'attendance_reminder',
  'profile_reminder',
  'new_event_notice',
  'start_mention',
  'signup_edit',
  'announcement_edit',
  'scheduled_event_create',
  'scheduled_event_update',
  'scheduled_event_delete',
  'mark_interested',
  'signup_reminder_dm',
  'tournament_dm',
  'template_post',
  'admin_channel_post',
  'server_manage_roles',
  'server_manage_channels',
  'server_move_members',
  'category_manage',
  'voice_channel_manage',
]);
export type ActionKind = z.infer<typeof ActionKindSchema>;

export const BlockerSchema = z.object({
  code: z.enum([
    'missing_reference',
    'forum_requires_tag',
    'communication_timeout',
    'role_not_mentionable',
    'role_missing',
    'thread_archived',
    'thread_locked',
    'private_thread_access',
    'role_above_bot',
    'role_managed_by_integration',
    'role_has_permissions',
    'role_has_overwrites',
    'bot_cannot_edit_channel',
    'manage_permissions_requires_overwrite',
    'category_overwrites_exceed_bot',
  ]),
  detail: z.union([z.string(), z.null()]),
  role_id: z.union([z.string(), z.null()]),
  missing: z.array(z.string()),
  role_name: z.union([z.string(), z.null()]),
  bot_role_name: z.union([z.string(), z.null()]),
  channels: z.array(z.string()),
});
export type Blocker = z.infer<typeof BlockerSchema>;

export const DestinationSchema = z.object({
  kind: z.enum(['channel', 'thread', 'guild', 'dm', 'none']),
  channel_id: z.union([z.string(), z.null()]),
  parent_id: z.union([z.string(), z.null()]),
  name: z.union([z.string(), z.null()]),
  channel_type: z.union([z.number().int(), z.null()]),
  source: z.union([
    z.enum([
      'configured',
      'fallback',
      'posted',
      'prospective',
      'guild',
      'recipient',
    ]),
    z.null(),
  ]),
});
export type Destination = z.infer<typeof DestinationSchema>;

export const PermissionCheckInSchema = z
  .object({
    key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9_-]{0,63}$')),
    action: ActionKindSchema,
    channel_id: z.union([
      z.string().regex(new RegExp('^[0-9]{17,20}$')),
      z.null(),
    ]),
    role_ids: z
      .array(z.string().regex(new RegExp('^[0-9]{17,20}$')))
      .max(25)
      .optional(),
    include_rsvp: z.boolean(),
    fallback: z.boolean().optional(),
  })
  .strict();
export type PermissionCheckIn = z.infer<typeof PermissionCheckInSchema>;

export const PermissionCheckResultSchema = z.object({
  key: z.string(),
  action: ActionKindSchema,
  status: z.enum([
    'verified',
    'missing_permissions',
    'unconfigured',
    'unknown',
    'unsupported',
    'not_applicable',
  ]),
  destination: DestinationSchema,
  required_all: z.array(z.string()),
  required_any: z.array(z.array(z.string())),
  missing: z.array(z.string()),
  granted: z.union([z.array(z.string()), z.null()]),
  effective_permissions: z.union([z.string(), z.null()]),
  raw_permissions: z.union([z.string(), z.null()]),
  base_granted: z.union([z.array(z.string()), z.null()]),
  bypass: z.union([z.enum(['owner', 'administrator']), z.null()]),
  blockers: z.array(BlockerSchema),
  reason: z.union([
    z.enum([
      'no_server_configured',
      'no_channel_configured',
      'bot_unavailable',
      'credential_unavailable',
      'forbidden_read',
      'resource_unavailable',
      'rate_limited',
      'network_error',
      'malformed_snapshot',
      'pending_signup_post',
      'unsupported_channel_type',
      'unsupported_endpoint',
    ]),
    z.null(),
  ]),
  checked_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  expires_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  retry_after_seconds: z.union([z.number().int(), z.null()]),
  refresh_state: z.union([
    z.enum(['fresh', 'cached', 'coalesced', 'throttled']),
    z.null(),
  ]),
});
export type PermissionCheckResult = z.infer<typeof PermissionCheckResultSchema>;

export const PermissionChecksRequestSchema = z
  .object({
    refresh: z.boolean(),
    checks: z.array(PermissionCheckInSchema).min(1).max(20),
  })
  .strict();
export type PermissionChecksRequest = z.infer<
  typeof PermissionChecksRequestSchema
>;

export const PermissionChecksResponseSchema = z.object({
  guild_id: z.union([z.string(), z.null()]),
  checks: z.array(PermissionCheckResultSchema),
});
export type PermissionChecksResponse = z.infer<
  typeof PermissionChecksResponseSchema
>;

export const PermissionFlagSchema = z.enum([
  'CREATE_INSTANT_INVITE',
  'KICK_MEMBERS',
  'BAN_MEMBERS',
  'ADMINISTRATOR',
  'MANAGE_CHANNELS',
  'MANAGE_GUILD',
  'ADD_REACTIONS',
  'VIEW_AUDIT_LOG',
  'PRIORITY_SPEAKER',
  'STREAM',
  'VIEW_CHANNEL',
  'SEND_MESSAGES',
  'SEND_TTS_MESSAGES',
  'MANAGE_MESSAGES',
  'EMBED_LINKS',
  'ATTACH_FILES',
  'READ_MESSAGE_HISTORY',
  'MENTION_EVERYONE',
  'USE_EXTERNAL_EMOJIS',
  'VIEW_GUILD_INSIGHTS',
  'CONNECT',
  'SPEAK',
  'MUTE_MEMBERS',
  'DEAFEN_MEMBERS',
  'MOVE_MEMBERS',
  'USE_VAD',
  'CHANGE_NICKNAME',
  'MANAGE_NICKNAMES',
  'MANAGE_ROLES',
  'MANAGE_WEBHOOKS',
  'MANAGE_GUILD_EXPRESSIONS',
  'USE_APPLICATION_COMMANDS',
  'REQUEST_TO_SPEAK',
  'MANAGE_EVENTS',
  'MANAGE_THREADS',
  'CREATE_PUBLIC_THREADS',
  'CREATE_PRIVATE_THREADS',
  'USE_EXTERNAL_STICKERS',
  'SEND_MESSAGES_IN_THREADS',
  'USE_EMBEDDED_ACTIVITIES',
  'MODERATE_MEMBERS',
  'VIEW_CREATOR_MONETIZATION_ANALYTICS',
  'USE_SOUNDBOARD',
  'CREATE_GUILD_EXPRESSIONS',
  'CREATE_EVENTS',
  'USE_EXTERNAL_SOUNDS',
  'SEND_VOICE_MESSAGES',
  'SEND_POLLS',
  'USE_EXTERNAL_APPS',
]);
export type PermissionFlag = z.infer<typeof PermissionFlagSchema>;

export const ManagementChecksRequestSchema = z
  .object({
    admin_role_id: z.union([
      z.string().regex(new RegExp('^[0-9]{17,20}$')),
      z.null(),
    ]),
    staff_role_id: z.union([
      z.string().regex(new RegExp('^[0-9]{17,20}$')),
      z.null(),
    ]),
    admin_permissions: z.union([
      z.array(PermissionFlagSchema).max(50),
      z.null(),
    ]),
    staff_permissions: z.union([
      z.array(PermissionFlagSchema).max(50),
      z.null(),
    ]),
    category_ids: z.union([
      z.array(z.string().regex(new RegExp('^[0-9]{17,20}$'))).max(5),
      z.null(),
    ]),
    refresh: z.boolean(),
  })
  .strict();
export type ManagementChecksRequest = z.infer<
  typeof ManagementChecksRequestSchema
>;

export const PermissionChecksApiSchema = z.object({
  request: PermissionChecksRequestSchema,
  response: PermissionChecksResponseSchema,
  management_request: ManagementChecksRequestSchema,
});
export type PermissionChecksApi = z.infer<typeof PermissionChecksApiSchema>;
