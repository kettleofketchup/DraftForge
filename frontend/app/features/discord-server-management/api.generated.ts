// GENERATED FILE - DO NOT EDIT.
// Source: backend/discordbot/server_management/schemas_channels.py
// Regenerate with: just py::gen-discord-server-management-api
import { z } from 'zod';

export const AddCategoryRequestSchema = z
  .object({
    mode: z.enum(['create', 'adopt']),
    name: z.union([z.string().min(1).max(100), z.null()]).optional(),
    channel_id: z
      .union([z.string().regex(new RegExp('^\\d{17,20}$')), z.null()])
      .optional(),
    confirm: z.boolean().optional(),
  })
  .strict();
export type AddCategoryRequest = z.infer<typeof AddCategoryRequestSchema>;

export const ChannelJobOutcomeSchema = z.object({
  outcome: z.string(),
  record_id: z.union([z.number().int(), z.null()]),
  kind: z.union([z.enum(['team_voice', 'lobby_voice']), z.null()]),
  team_pk: z.union([z.number().int(), z.null()]),
  event_team_pk: z.union([z.number().int(), z.null()]),
  channel_id: z.union([z.string(), z.null()]),
  name: z.union([z.string(), z.null()]),
  unclaimed_same_name: z.union([z.string(), z.null()]),
  unmute_failed: z.array(z.number().int()),
});
export type ChannelJobOutcome = z.infer<typeof ChannelJobOutcomeSchema>;

export const ChannelRefSchema = z.object({ id: z.string(), name: z.string() });
export type ChannelRef = z.infer<typeof ChannelRefSchema>;

export const CreateTeamChannelsRequestSchema = z
  .object({
    category_id: z.string().regex(new RegExp('^\\d{17,20}$')),
    create_lobby: z.boolean().optional(),
  })
  .strict();
export type CreateTeamChannelsRequest = z.infer<
  typeof CreateTeamChannelsRequestSchema
>;

export const IncludeChannelRequestSchema = z
  .object({ channel_id: z.string().regex(new RegExp('^\\d{17,20}$')) })
  .strict();
export type IncludeChannelRequest = z.infer<typeof IncludeChannelRequestSchema>;

export const JobAcceptedSchema = z.object({ job_id: z.string() });
export type JobAccepted = z.infer<typeof JobAcceptedSchema>;

export const MoveOutcomeSchema = z.object({
  user_pk: z.number().int(),
  outcome: z.enum([
    'moved',
    'not_in_voice',
    'not_in_guild',
    'outside_category',
    'no_discord',
    'no_team_channel',
    'no_lobby',
    'bot_cannot_move_here',
    'failed',
  ]),
  detail: z.union([z.string(), z.null()]),
});
export type MoveOutcome = z.infer<typeof MoveOutcomeSchema>;

export const JobStatusSchema = z.object({
  job_id: z.string(),
  kind: z.enum(['create', 'remove', 'move_to_teams', 'move_to_lobby']),
  state: z.enum(['queued', 'running', 'done', 'partial', 'failed']),
  progress: z.union([z.number().int(), z.null()]),
  total: z.union([z.number().int(), z.null()]),
  error: z.union([z.string(), z.null()]),
  moves: z.array(MoveOutcomeSchema),
  channels: z.array(ChannelJobOutcomeSchema),
});
export type JobStatus = z.infer<typeof JobStatusSchema>;

export const MoveRequestSchema = z
  .object({ direction: z.enum(['to_teams', 'to_lobby']) })
  .strict();
export type MoveRequest = z.infer<typeof MoveRequestSchema>;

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
  'SET_VOICE_CHANNEL_STATUS',
  'SEND_POLLS',
  'USE_EXTERNAL_APPS',
  'PIN_MESSAGES',
  'BYPASS_SLOWMODE',
]);
export type PermissionFlag = z.infer<typeof PermissionFlagSchema>;

export const ConfirmRequiredSchema = z.object({
  existing_member_count: z.union([z.number().int(), z.null()]),
  bits_to_clear: z.union([z.array(PermissionFlagSchema), z.null()]),
  excluded_channels: z.union([z.array(ChannelRefSchema), z.null()]),
  replaced_overwrites: z.union([z.array(ChannelRefSchema), z.null()]),
  unauthorized_bits: z.union([z.array(PermissionFlagSchema), z.null()]),
});
export type ConfirmRequired = z.infer<typeof ConfirmRequiredSchema>;

export const ManagedCategoryConfigSchema = z.object({
  id: z.number().int(),
  channel_id: z.string(),
  name: z.string(),
  state: z.enum(['active', 'removing', 'missing']),
  origin: z.enum(['created', 'adopted']),
  authorized_permissions: z.array(PermissionFlagSchema),
  bits_not_authorized: z.array(PermissionFlagSchema),
  excluded_channels: z.array(ChannelRefSchema),
  lobby_channel_id: z.union([z.string(), z.null()]),
  last_applied_at: z.union([z.string().datetime({ offset: true }), z.null()]),
});
export type ManagedCategoryConfig = z.infer<typeof ManagedCategoryConfigSchema>;

export const ManagementChecksRequestSchema = z
  .object({
    admin_role_id: z
      .union([z.string().regex(new RegExp('^\\d{17,20}$')), z.null()])
      .optional(),
    staff_role_id: z
      .union([z.string().regex(new RegExp('^\\d{17,20}$')), z.null()])
      .optional(),
    admin_permissions: z
      .union([z.array(PermissionFlagSchema).max(50), z.null()])
      .optional(),
    staff_permissions: z
      .union([z.array(PermissionFlagSchema).max(50), z.null()])
      .optional(),
    category_ids: z
      .union([
        z.array(z.string().regex(new RegExp('^\\d{17,20}$'))).max(5),
        z.null(),
      ])
      .optional(),
    refresh: z.boolean().optional(),
  })
  .strict();
export type ManagementChecksRequest = z.infer<
  typeof ManagementChecksRequestSchema
>;

export const RoleMembersPreviewSchema = z.object({
  linked: z.number().int(),
  unlinked: z.number().int(),
  unverified_link: z.number().int(),
});
export type RoleMembersPreview = z.infer<typeof RoleMembersPreviewSchema>;

export const RoleSlotConfigSchema = z.object({
  id: z.union([z.string(), z.null()]),
  name: z.string(),
  origin: z.union([z.enum(['created', 'adopted']), z.null()]),
  missing: z.boolean(),
  permissions: z.array(PermissionFlagSchema),
});
export type RoleSlotConfig = z.infer<typeof RoleSlotConfigSchema>;

export const ServerManagementErrorSchema = z.object({
  detail: z.string(),
  code: z.enum([
    'not_permitted',
    'not_found',
    'role_already_set',
    'role_being_revoked',
    'role_has_denies',
    'unknown_id',
    'management_disabled',
    'bot_missing',
    'stale_config',
    'unverified_guild',
    'setup_incomplete',
    'discord_authority_required',
    'discord_account_unlinked',
    'discord_account_unverified',
    'role_has_permissions',
    'role_has_overwrites',
    'role_managed',
    'role_held_by_bot',
    'role_above_bot',
    'role_in_use',
    'confirm_required',
    'sync_in_progress',
    'not_category',
    'category_limit',
    'category_full',
    'category_in_use',
    'category_not_empty',
    'guild_channel_limit',
    'guild_role_limit',
    'discord_error',
    'rate_limited',
    'invalid_request',
    'job_in_progress',
    'no_lobby',
    'enqueue_failed',
    'invalid_permissions',
  ]),
  discord_code: z.union([z.number().int(), z.null()]),
  retry_after: z.union([z.number(), z.null()]),
  missing: z.union([z.array(z.string()), z.null()]),
  channels: z.union([z.array(z.string()), z.null()]),
  confirm: z.union([ConfirmRequiredSchema, z.null()]),
  errors: z.union([z.array(z.record(z.string(), z.any())), z.null()]),
});
export type ServerManagementError = z.infer<typeof ServerManagementErrorSchema>;

export const ServerManagementPatchSchema = z
  .object({
    enabled: z.union([z.boolean(), z.null()]).optional(),
    admin_role_name: z.union([z.string().min(1).max(100), z.null()]).optional(),
    staff_role_name: z.union([z.string().min(1).max(100), z.null()]).optional(),
    admin_permissions: z
      .union([z.array(PermissionFlagSchema), z.null()])
      .optional(),
    staff_permissions: z
      .union([z.array(PermissionFlagSchema), z.null()])
      .optional(),
  })
  .strict();
export type ServerManagementPatch = z.infer<typeof ServerManagementPatchSchema>;

export const SetRoleRequestSchema = z
  .object({
    which: z.enum(['admin', 'staff']),
    mode: z.enum(['create', 'adopt']),
    role_id: z
      .union([z.string().regex(new RegExp('^\\d{17,20}$')), z.null()])
      .optional(),
    clear_permissions: z.boolean().optional(),
    confirm: z.boolean().optional(),
  })
  .strict();
export type SetRoleRequest = z.infer<typeof SetRoleRequestSchema>;

export const SetupItemSchema = z.object({
  status: z.enum(['ok', 'missing']),
  reason: z.union([z.string(), z.null()]),
});
export type SetupItem = z.infer<typeof SetupItemSchema>;

export const SetupChecklistSchema = z.object({
  verified_guild: SetupItemSchema,
  server_bits: SetupItemSchema,
  admin_role: SetupItemSchema,
  staff_role: SetupItemSchema,
  category: SetupItemSchema,
});
export type SetupChecklist = z.infer<typeof SetupChecklistSchema>;

export const SyncQueuedSchema = z.object({ sync_state: z.literal('queued') });
export type SyncQueued = z.infer<typeof SyncQueuedSchema>;

export const SyncStatusSchema = z.object({
  state: z.enum(['idle', 'queued', 'running', 'ok', 'partial', 'failed']),
  generation: z.number().int(),
  requested_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  started_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  finished_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  summary: z.record(z.string(), z.any()),
});
export type SyncStatus = z.infer<typeof SyncStatusSchema>;

export const TeamChannelCategorySchema = z.object({
  id: z.number().int(),
  channel_id: z.string(),
  name: z.string(),
  lobby_channel_id: z.union([z.string(), z.null()]),
});
export type TeamChannelCategory = z.infer<typeof TeamChannelCategorySchema>;

export const TeamChannelMemberSchema = z.object({
  user_pk: z.number().int(),
  linked: z.boolean(),
});
export type TeamChannelMember = z.infer<typeof TeamChannelMemberSchema>;

export const TeamChannelRecordSchema = z.object({
  id: z.number().int(),
  kind: z.enum(['team_voice', 'lobby_voice']),
  state: z.enum([
    'creating',
    'active',
    'pending_delete',
    'deleted',
    'missing',
    'abandoned',
  ]),
  name: z.string(),
  channel_id: z.union([z.string(), z.null()]),
  parent_id: z.string(),
  user_limit: z.number().int(),
  team_pk: z.union([z.number().int(), z.null()]),
  event_team_pk: z.union([z.number().int(), z.null()]),
  delete_after: z.union([z.string().datetime({ offset: true }), z.null()]),
  delete_attempts: z.number().int(),
  last_error: z.union([z.string(), z.null()]),
});
export type TeamChannelRecord = z.infer<typeof TeamChannelRecordSchema>;

export const TeamChannelTeamSchema = z.object({
  team_pk: z.union([z.number().int(), z.null()]),
  event_team_pk: z.union([z.number().int(), z.null()]),
  name: z.string(),
  size: z.number().int(),
  record_id: z.union([z.number().int(), z.null()]),
  members: z.array(TeamChannelMemberSchema),
});
export type TeamChannelTeam = z.infer<typeof TeamChannelTeamSchema>;

export const TeamChannelsResponseSchema = z.object({
  scope_kind: z.enum(['tournament', 'event']),
  scope_id: z.number().int(),
  enabled: z.boolean(),
  can_manage: z.boolean(),
  in_progress: z.boolean(),
  category_id: z.union([z.string(), z.null()]),
  lobby: z.union([ChannelRefSchema, z.null()]),
  categories: z.array(TeamChannelCategorySchema),
  teams: z.array(TeamChannelTeamSchema),
  records: z.array(TeamChannelRecordSchema),
  job: z.union([JobStatusSchema, z.null()]),
});
export type TeamChannelsResponse = z.infer<typeof TeamChannelsResponseSchema>;

export const UpdateCategoryRequestSchema = z
  .object({
    lobby_channel_id: z.union([
      z.string().regex(new RegExp('^\\d{17,20}$')),
      z.null(),
    ]),
  })
  .strict();
export type UpdateCategoryRequest = z.infer<typeof UpdateCategoryRequestSchema>;

export const ViewerSchema = z.object({ can_manage: z.boolean() });
export type Viewer = z.infer<typeof ViewerSchema>;

export const ServerManagementConfigSchema = z.object({
  enabled: z.boolean(),
  state: z.enum(['disabled', 'enabled', 'revoking']),
  guild_id: z.union([z.string(), z.null()]),
  verified: z.boolean(),
  stale: z.boolean(),
  verified_at: z.union([z.string().datetime({ offset: true }), z.null()]),
  admin_role: RoleSlotConfigSchema,
  staff_role: RoleSlotConfigSchema,
  categories: z.array(ManagedCategoryConfigSchema),
  sync: SyncStatusSchema,
  role_members_preview: RoleMembersPreviewSchema,
  setup: SetupChecklistSchema,
  viewer: ViewerSchema,
});
export type ServerManagementConfig = z.infer<
  typeof ServerManagementConfigSchema
>;

export const DiscordTeamChannelsApiSchema = z.object({
  config: ServerManagementConfigSchema,
  patch: ServerManagementPatchSchema,
  set_role: SetRoleRequestSchema,
  add_category: AddCategoryRequestSchema,
  update_category: UpdateCategoryRequestSchema,
  include_channel: IncludeChannelRequestSchema,
  sync_queued: SyncQueuedSchema,
  error: ServerManagementErrorSchema,
  checks_request: ManagementChecksRequestSchema,
  team_channels: TeamChannelsResponseSchema,
  create_team_channels: CreateTeamChannelsRequestSchema,
  move: MoveRequestSchema,
  job_accepted: JobAcceptedSchema,
  job_status: JobStatusSchema,
});
export type DiscordTeamChannelsApi = z.infer<
  typeof DiscordTeamChannelsApiSchema
>;
