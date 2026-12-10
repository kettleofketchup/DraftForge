import { describe, expect, it, vi } from 'vitest';
import {
  applyServerFieldErrors,
  HERO_DRAFT_CONFIG_ERROR_PATHS,
} from '../applyServerFieldErrors';

const DETAIL =
  'Choose a Deadlock hero-draft preset before enabling auto-create.';

const axiosError = (data: unknown) => ({ response: { status: 400, data } });

describe('applyServerFieldErrors', () => {
  it('maps the server detail strings onto the field', () => {
    const setError = vi.fn();
    expect(
      applyServerFieldErrors(
        { setError },
        axiosError({ hero_draft_config: [DETAIL] }),
        HERO_DRAFT_CONFIG_ERROR_PATHS,
      ),
    ).toBe(true);
    expect(setError).toHaveBeenCalledWith('hero_draft_config', {
      type: 'server',
      message: DETAIL,
    });
  });

  it('follows a nested path', () => {
    const setError = vi.fn();
    expect(
      applyServerFieldErrors(
        { setError },
        axiosError({ draft_options: { hero_draft_config: ['a', 'b'] } }),
        { 'draft_options.hero_draft_config': 'hero_draft_config' },
      ),
    ).toBe(true);
    expect(setError).toHaveBeenCalledWith('hero_draft_config', {
      type: 'server',
      message: 'a b',
    });
  });

  it('returns false for an unrelated body', () => {
    const setError = vi.fn();
    expect(
      applyServerFieldErrors(
        { setError },
        axiosError({ name: ['Required'] }),
        HERO_DRAFT_CONFIG_ERROR_PATHS,
      ),
    ).toBe(false);
    expect(
      applyServerFieldErrors(
        { setError },
        new Error('Network'),
        HERO_DRAFT_CONFIG_ERROR_PATHS,
      ),
    ).toBe(false);
    expect(setError).not.toHaveBeenCalled();
  });
});
