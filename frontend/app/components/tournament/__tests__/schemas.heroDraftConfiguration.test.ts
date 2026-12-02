import { describe, expect, it } from 'vitest';
import { TournamentSchema } from '../schemas';

const fields = TournamentSchema.pick({ draft_options: true });
const timers = {
  timer_enabled: true,
  grace_time_ms: 30000,
  reserve_time_ms: 30000,
  timeout_action: 'skip_turn',
};

describe('tournament hero draft owner configuration transport', () => {
  it('retains stored selections and read-only successor status', () => {
    const value = {
      draft_options: {
        ...timers,
        hero_draft_config: {
          schema_version: 1,
          preset_key: 'example',
          preset_version: '1',
        },
        hero_draft_config_status: {
          state: 'superseded',
          resolved_preset_version: '2',
          code: null,
        },
      },
    };
    expect(fields.parse(value)).toEqual(value);
  });

  it('does not require additive owner fields', () => {
    expect(fields.parse({ draft_options: timers })).toEqual({
      draft_options: timers,
    });
  });
});
