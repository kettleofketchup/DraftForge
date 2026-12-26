import { describe, expect, it } from 'vitest';
import { OrgFeatureRowsSchema } from '../schemas';

const row = (feature: string) => ({
  feature,
  enabled: false,
  notes: '',
  enabled_by: null,
  enabled_at: null,
});

describe('OrgFeatureRowsSchema', () => {
  it('accepts every feature row the backend returns, subdomain included', () => {
    const parsed = OrgFeatureRowsSchema.parse([
      row('conduct'),
      row('contributions'),
      row('leadership'),
      row('mmr_sync'),
      row('promotion'),
      row('subdomain'),
    ]);
    expect(parsed.map((r) => r.feature)).toEqual([
      'conduct',
      'contributions',
      'leadership',
      'mmr_sync',
      'promotion',
      'subdomain',
    ]);
  });

  it('rejects an unknown feature key', () => {
    expect(() => OrgFeatureRowsSchema.parse([row('bogus')])).toThrow();
  });
});
