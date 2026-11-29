// @vitest-environment jsdom
import { renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const fetchLeague = vi.fn();
vi.mock('~/components/api/api', () => ({ fetchLeague }));

const { useLeague } = await import('../useLeague');

describe('useLeague without a usable id', () => {
  it.each([
    ['NaN', Number.NaN],
    ['undefined', undefined],
  ])('stops loading for %s instead of spinning', async (_, pk) => {
    const { result } = renderHook(() => useLeague(pk));
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.league).toBeNull();
    expect(fetchLeague).not.toHaveBeenCalled();
  });
});
