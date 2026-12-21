import { describe, expect, it } from 'vitest';
import { extractApiError, extractApiErrorCode } from '../apiError';

const wrap = (data: unknown) => ({ response: { data } });

describe('extractApiErrorCode', () => {
  it('reads code and field', () => {
    expect(
      extractApiErrorCode(
        wrap({
          error: 'nope',
          reasons: [],
          code: 'steam_account_not_found',
          field: 'steam_account_id',
        }),
      ),
    ).toEqual({ code: 'steam_account_not_found', field: 'steam_account_id' });
  });

  it('reads a code without a field', () => {
    expect(extractApiErrorCode(wrap({ error: 'x', code: 'c' }))).toEqual({
      code: 'c',
    });
  });

  it('ignores DRF field-list shapes and non-string values', () => {
    expect(extractApiErrorCode(wrap({ code: ['bad'], field: 3 }))).toEqual({});
  });

  it('returns an empty object for errors without a body', () => {
    expect(extractApiErrorCode(new Error('network'))).toEqual({});
    expect(extractApiErrorCode(undefined)).toEqual({});
    expect(extractApiErrorCode(wrap('text'))).toEqual({});
  });

  it('leaves extractApiError reading the message', () => {
    expect(extractApiError(wrap({ error: 'msg', code: 'c' }))).toBe('msg');
  });
});
