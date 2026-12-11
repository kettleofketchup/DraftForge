import { z } from 'zod';

const STEAM_ACCOUNT_ID_MAX = 2 ** 32 - 1;

export const friendIdInputSchema = z
  .string()
  .trim()
  .max(20)
  .regex(/^[0-9]*$/, 'Friend ID must be digits only')
  .refine(
    (v) => v === '' || (Number(v) >= 1 && Number(v) <= STEAM_ACCOUNT_ID_MAX),
    `Friend ID must be between 1 and ${STEAM_ACCOUNT_ID_MAX}`,
  );

export function friendIdNotFoundHint(friendId: string): string {
  return `Steam couldn't find ${friendId}. Check the number on your Dota 2 profile or Steam friends page.`;
}

export function verifiedFriendIdNote(verifiedBy?: string | null): string {
  return `Verified by ${verifiedBy || 'site staff'}, contact them to change it`;
}

export function profileEditUrl(userPk: number): string {
  return `/user/${userPk}?edit=true`;
}
