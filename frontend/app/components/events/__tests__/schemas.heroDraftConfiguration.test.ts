import { describe, expect, it } from 'vitest';
import { eventResponseSchema } from '../schemas';

const fields = eventResponseSchema.pick({
  hero_draft_config: true,
  hero_draft_config_status: true,
});

describe('event hero draft configuration transport', () => {
  it.each([
    null,
    { schema_version: 1, preset_key: 'example', preset_version: '1' },
    { future: true },
  ])(
    'retains raw stored selection %j without treating it as executable rules',
    (selection) => {
      const value = {
        hero_draft_config: selection,
        hero_draft_config_status: {
          state: 'invalid',
          resolved_preset_version: null,
          code: 'hero_draft_preset_unknown',
        },
      };
      expect(fields.parse(value)).toEqual(value);
    },
  );

  it('allows older responses without additive fields', () => {
    expect(fields.parse({})).toEqual({});
  });
});
