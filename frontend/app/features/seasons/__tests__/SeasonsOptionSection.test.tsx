// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { getSeasonSettings, updateSeasonSettings } from '../api';
import { SeasonsOptionSection } from '../components/SeasonsOptionSection';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  getSeasonSettings: vi.fn(),
  updateSeasonSettings: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(getSeasonSettings).mockResolvedValue({ enabled: false });
  vi.mocked(updateSeasonSettings).mockResolvedValue({ enabled: true });
});
afterEach(cleanup);

describe('SeasonsOptionSection', () => {
  it('toggles seasons through the settings PUT and refreshes the league', async () => {
    const onUpdate = vi.fn();
    renderWithClient(
      <SeasonsOptionSection
        leagueId={3}
        initialEnabled={false}
        onUpdate={onUpdate}
      />,
    );
    const toggle = screen.getByTestId('league-seasons-enabled');
    expect(toggle).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(toggle);
    await waitFor(() =>
      expect(updateSeasonSettings).toHaveBeenCalledWith(3, { enabled: true }),
    );
    await waitFor(() => expect(onUpdate).toHaveBeenCalled());
  });

  it('has no form and only type="button" buttons', () => {
    const { container } = renderWithClient(
      <SeasonsOptionSection leagueId={3} initialEnabled />,
    );
    expect(container.querySelector('form')).toBeNull();
    const buttons = Array.from(container.querySelectorAll('button'));
    expect(buttons.length).toBeGreaterThan(0);
    for (const b of buttons) expect(b).toHaveAttribute('type', 'button');
  });

  it('does not submit an enclosing form', async () => {
    const onSubmit = vi.fn((e: Event) => e.preventDefault());
    const { container } = renderWithClient(
      <form onSubmit={(e) => onSubmit(e.nativeEvent)}>
        <SeasonsOptionSection leagueId={3} initialEnabled={false} />
      </form>,
    );
    fireEvent.click(screen.getByTestId('league-seasons-enabled'));
    await waitFor(() => expect(updateSeasonSettings).toHaveBeenCalled());
    expect(onSubmit).not.toHaveBeenCalled();
    expect(container.querySelectorAll('form')).toHaveLength(1);
  });
});
