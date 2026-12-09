import { describe, expect, it } from 'vitest';
import { FEATURE_KEYS, OrgFeatureRowsSchema } from '../schemas';

const row = (feature: string) => ({
  feature,
  enabled: false,
  notes: '',
  enabled_by: null,
  enabled_at: null,
});

describe('OrgFeatureRowsSchema', () => {
  it('accepts every feature row the backend returns, leadership included', () => {
    const parsed = OrgFeatureRowsSchema.parse([
      row('conduct'),
      row('contributions'),
      row('leadership'),
      row('mmr_sync'),
      row('promotion'),
    ]);
    expect(parsed.map((r) => r.feature)).toEqual([
      'conduct',
      'contributions',
      'leadership',
      'mmr_sync',
      'promotion',
    ]);
  });

  it('parses the backend feature list including disabled dm_delivery', () => {
    const keys = [
      'conduct',
      'contributions',
      'dm_delivery',
      'leadership',
      'mmr_sync',
      'promotion',
    ];
    const parsed = OrgFeatureRowsSchema.parse(keys.map(row));
    expect(parsed.map((r) => r.feature)).toEqual(keys);
    expect(parsed.find((r) => r.feature === 'dm_delivery')).toEqual(
      row('dm_delivery'),
    );
    expect(FEATURE_KEYS).toContain('dm_delivery');
  });

  it('rejects an unknown feature key', () => {
    expect(() => OrgFeatureRowsSchema.parse([row('bogus')])).toThrow();
  });
});
