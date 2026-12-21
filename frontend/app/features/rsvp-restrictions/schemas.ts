import { z } from 'zod';

export const RESTRICTION_REASON_MAX = 500;

const personSchema = z
  .object({
    pk: z.number(),
    username: z.string().nullable().optional(),
    nickname: z.string().nullable().optional(),
    discordNickname: z.string().nullable().optional(),
    discordId: z.string().nullable().optional(),
    avatar: z.string().nullable().optional(),
    avatarUrl: z.string().nullable().optional(),
  })
  .passthrough();

export const ActiveRestrictionSchema = z.object({
  id: z.number(),
  user_id: z.number(),
  expires_at: z.string().nullable(),
  created_at: z.string(),
});
export type ActiveRestriction = z.infer<typeof ActiveRestrictionSchema>;

export const ActiveRestrictionListSchema = z.array(ActiveRestrictionSchema);

export const RestrictionRowSchema = z.object({
  id: z.number(),
  user_id: z.number(),
  reason: z.string(),
  created_at: z.string(),
  created_by: personSchema.nullable(),
  expires_at: z.string().nullable(),
  lifted_at: z.string().nullable(),
  lifted_by: personSchema.nullable(),
  active: z.boolean(),
});
export type RestrictionRow = z.infer<typeof RestrictionRowSchema>;

export const MemberRestrictionsSchema = z.object({
  active: RestrictionRowSchema.nullable(),
  history: z.array(RestrictionRowSchema),
});
export type MemberRestrictions = z.infer<typeof MemberRestrictionsSchema>;

/** The add form: a required reason and an optional future expiry. */
export function addRestrictionFormSchema(now: () => Date = () => new Date()) {
  return z.object({
    reason: z
      .string()
      .trim()
      .min(1, 'Give a reason.')
      .max(
        RESTRICTION_REASON_MAX,
        `Keep it under ${RESTRICTION_REASON_MAX} characters.`,
      ),
    expires_at: z
      .string()
      .refine((value) => value === '' || !Number.isNaN(Date.parse(value)), {
        message: 'Enter a valid date and time.',
      })
      .refine((value) => value === '' || new Date(value) > now(), {
        message: 'Pick a time in the future.',
      }),
  });
}
export type AddRestrictionForm = z.infer<
  ReturnType<typeof addRestrictionFormSchema>
>;

export type AddRestrictionBody = { reason: string; expires_at: string | null };

/** Form values to the request body; the expiry is sent as an ISO instant. */
export function toAddBody(values: AddRestrictionForm): AddRestrictionBody {
  return {
    reason: values.reason.trim(),
    expires_at: values.expires_at
      ? new Date(values.expires_at).toISOString()
      : null,
  };
}
