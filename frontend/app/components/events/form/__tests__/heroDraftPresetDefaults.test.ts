import { describe, expect, it } from 'vitest';
import {
  currentDefaultSelection,
  presetDefaultFrom,
} from '../heroDraftPresetDefaults';

const V1 = {
  schema_version: 1,
  preset_key: 'dota-captains',
  preset_version: '1',
};

describe('currentDefaultSelection', () => {
  it('upgrades a superseded stored default to its successor', () => {
    expect(
      currentDefaultSelection({
        game_type: 1,
        hero_draft_config: V1,
        hero_draft_config_status: {
          state: 'superseded',
          resolved_preset_version: '2',
          code: null,
        },
      }),
    ).toEqual({ ...V1, preset_version: '2' });
  });

  it('keeps a current stored default', () => {
    expect(
      currentDefaultSelection({
        game_type: 1,
        hero_draft_config: V1,
        hero_draft_config_status: {
          state: 'current',
          resolved_preset_version: '1',
          code: null,
        },
      }),
    ).toEqual(V1);
  });

  it('returns null for missing or invalid defaults', () => {
    expect(currentDefaultSelection(undefined)).toBeNull();
    expect(
      currentDefaultSelection({ game_type: 1, hero_draft_config: 'bad' }),
    ).toBeNull();
  });
});

describe('presetDefaultFrom', () => {
  it('applies the upgrade for the matching game only', () => {
    const lookup = presetDefaultFrom({
      game_type: 1,
      hero_draft_config: V1,
      hero_draft_config_status: {
        state: 'superseded',
        resolved_preset_version: '2',
        code: null,
      },
    });
    expect(lookup(1)).toEqual({ ...V1, preset_version: '2' });
    expect(lookup(2)).toBeNull();
    expect(presetDefaultFrom(undefined)(1)).toBeUndefined();
  });
});
