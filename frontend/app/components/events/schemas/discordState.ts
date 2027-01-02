import { z } from 'zod';

export const discordEventMsgSchema = z.object({
  id: z.number(),
  channel_id: z.string(),
  channel_type: z.string(),
  message_id: z.string().nullable(),
  thread_id: z.string().nullable(),
  has_posted: z.boolean(),
  message_last_updated: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const LogCategory = {
  SYSTEM: 1,
  INTERACTION: 2,
  SIGNUP: 3,
  NOTIFICATION: 4,
} as const;

export const LOG_CATEGORY_LABELS: Record<number, string> = {
  [LogCategory.SYSTEM]: 'System',
  [LogCategory.INTERACTION]: 'Interaction',
  [LogCategory.SIGNUP]: 'Signup',
  [LogCategory.NOTIFICATION]: 'Notification',
};

export const discordEventLogSchema = z.object({
  id: z.number(),
  category: z.number(),
  category_display: z.string(),
  action: z.string(),
  target_type: z.string(),
  discord_user_id: z.string(),
  discord_username: z.string(),
  nickname: z.string().nullable(),
  username: z.string().nullable(),
  avatar: z.string().nullable(),
  message_id: z.string().nullable(),
  status_code: z.number().nullable(),
  error_message: z.string(),
  success: z.boolean(),
  created_at: z.string(),
});

export const discordEventDMSchema = z.object({
  id: z.number(),
  dm_type: z.number(),
  dm_type_display: z.string(),
  username: z.string().nullable(),
  nickname: z.string().nullable(),
  avatar: z.string().nullable(),
  discord_user_id: z.string().nullable(),
  can_send: z.boolean(),
  message_id: z.string().nullable(),
  sent_at: z.string().nullable(),
  delivered: z.boolean(),
  status: z.string().nullish(),
  error_code: z.number().nullish(),
  created_at: z.string(),
});

export const discordEventStateSchema = z.object({
  id: z.number(),
  guild_id: z.string(),
  scheduled_event_id: z.string().nullable(),
  signup_message: discordEventMsgSchema.nullable(),
  announcement: discordEventMsgSchema.nullable(),
  logs: z.array(discordEventLogSchema),
  dms: z.array(discordEventDMSchema),
  created_at: z.string(),
  updated_at: z.string(),
});

export type DiscordEventState = z.infer<typeof discordEventStateSchema>;
