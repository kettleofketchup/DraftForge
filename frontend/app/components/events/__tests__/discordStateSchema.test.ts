import { expect, it } from 'vitest';
import { discordEventDMSchema } from '../schemas/discordState';

it('accepts a DM that Discord refused, which has no message id or sent time', () => {
  const dm = {
    id: 203,
    dm_type: 1,
    dm_type_display: 'Signup Reminder',
    username: 'player',
    nickname: 'Player',
    avatar: null,
    discord_user_id: '123456789012345678',
    can_send: true,
    message_id: null,
    sent_at: null,
    delivered: false,
    created_at: '2026-12-30T02:36:03Z',
  };

  expect(discordEventDMSchema.parse(dm)).toEqual(dm);
});
