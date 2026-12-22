import { describe, expect, it } from 'vitest';
import { eventResponseSchema } from '../schemas';

describe('eventResponseSchema steam_id_required', () => {
  const fields = eventResponseSchema.pick({ steam_id_required: true });

  it('keeps the computed Steam ID requirement', () => {
    expect(fields.parse({ steam_id_required: true }).steam_id_required).toBe(
      true,
    );
  });

  it('allows payloads without it', () => {
    expect(fields.parse({}).steam_id_required).toBeUndefined();
  });
});
