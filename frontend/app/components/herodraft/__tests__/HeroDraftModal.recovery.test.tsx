// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../../../backend/draft/tests/fixtures/configuration_full_state.json';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

const { transport, navigate } = vi.hoisted(() => ({
  navigate: vi.fn(),
  transport: {
    emit: (_raw: unknown) => {},
    state: (_s: unknown) => {},
  },
}));
vi.mock('~/features/tournament-viewer/queries', () => ({
  useCanEditTournamentFromServer: () => false,
}));

vi.mock('~/lib/websocket', () => ({
  getWebSocketManager: () => ({
    connect: (_url: string, opts: { onStateChange: (s: unknown) => void }) => {
      transport.state = opts.onStateChange;
      return 'conn';
    },
    subscribe: (_id: string, handler: (raw: unknown) => void) => {
      transport.emit = handler;
      return () => {};
    },
    disconnect: () => {},
    send: () => true,
  }),
}));
vi.mock('react-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router')>()),
  useNavigate: () => navigate,
}));
vi.mock('~/components/herodraft/HeroGrid', () => ({ HeroGrid: () => null }));

import { HeroDraftModal } from '~/components/herodraft/HeroDraftModal';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useHeroDraftStore } from '~/store/heroDraftStore';

const original = useHeroDraftStore.getState();
const store = () => useHeroDraftStore.getState();

function renderConnected(embedded = false, withActivityHeader = false): void {
  render(
    <MemoryRouter>
      <TooltipProvider>
        <SharedPopoverProvider>
          <HeroDraftModal
            draftId={fixture.id}
            open
            embedded={embedded}
            activityHeader={
              withActivityHeader ? (
                <div data-testid="activity-header-stub" />
              ) : undefined
            }
            onClose={() => {}}
          />
        </SharedPopoverProvider>
      </TooltipProvider>
    </MemoryRouter>,
  );
  act(() => {
    transport.state({ status: 'connected', error: null, reconnectAttempts: 0 });
    transport.emit({
      type: 'initial_state',
      draft_state: { ...fixture, tournament_id: 8 },
    });
  });
  expect(screen.getByTestId('herodraft-container')).toBeTruthy();
}

beforeEach(() => store().reset());
afterEach(() => {
  store().reset();
  useHeroDraftStore.setState(original, true);
});

describe('HeroDraftModal shell recovery controls', () => {
  it('shows the reconnecting badge and Retry after the socket drops', () => {
    renderConnected();
    act(() => {
      transport.state({
        status: 'reconnecting',
        error: null,
        reconnectAttempts: 1,
      });
    });
    expect(store().captureDispatchToken()).toBeNull();
    expect(screen.queryByTestId('herodraft-container')).toBeNull();
    expect(screen.getByTestId('herodraft-reconnecting')).toBeTruthy();
    const reconnect = vi.fn();
    act(() => useHeroDraftStore.setState({ reconnect }));
    fireEvent.click(screen.getByTestId('herodraft-reconnect-inline-btn'));
    expect(reconnect).toHaveBeenCalled();
  });

  it('shows the kicked overlay after a herodraft_kicked frame', () => {
    renderConnected();
    act(() => {
      transport.emit({ type: 'herodraft_kicked', reason: 'replaced' });
    });
    expect(store().captureDispatchToken()).toBeNull();
    expect(screen.getByTestId('herodraft-kicked-overlay')).toBeTruthy();
    expect(screen.getByTestId('herodraft-kicked-message')).toBeTruthy();
    expect(screen.getByTestId('herodraft-kicked-refresh-btn')).toBeTruthy();
    expect(screen.getByTestId('herodraft-kicked-close-btn')).toBeTruthy();
    expect(screen.queryByTestId('herodraft-reconnecting')).toBeNull();
  });

  it('returns to the bracket match from the kicked overlay', () => {
    navigate.mockClear();
    renderConnected();
    act(() => {
      transport.emit({ type: 'herodraft_kicked', reason: 'replaced' });
    });
    fireEvent.click(screen.getByTestId('herodraft-kicked-close-btn'));
    expect(navigate).toHaveBeenCalledWith(
      `/tournament/8/bracket/match/${fixture.game}`,
    );
  });

  it('keeps the embedded take-control action after a kick', () => {
    renderConnected(true);
    act(() => {
      transport.emit({ type: 'herodraft_kicked', reason: 'replaced' });
    });
    expect(screen.getByTestId('herodraft-kicked-recover-btn')).toBeTruthy();
    expect(screen.queryByTestId('herodraft-kicked-close-btn')).toBeNull();
  });

  it('keeps Activity kick and reconnect overlays inside the content region below the header', () => {
    renderConnected(true, true);
    const header = screen.getByTestId('activity-header-stub');
    const region = screen.getByTestId('herodraft-shell-region');
    const modal = screen.getByTestId('herodraft-modal');
    expect(header.parentElement).toBe(modal);
    expect(region.parentElement).toBe(modal);
    expect(region.className).toContain('relative');
    expect(region.className).toContain('flex-1');
    expect(region.contains(header)).toBe(false);

    act(() => {
      transport.state({
        status: 'reconnecting',
        error: null,
        reconnectAttempts: 1,
      });
    });
    const badge = screen.getByTestId('herodraft-reconnecting');
    expect(region.contains(badge)).toBe(true);
    expect(badge.parentElement).not.toBe(modal);

    act(() => {
      transport.emit({ type: 'herodraft_kicked', reason: 'replaced' });
    });
    const overlay = screen.getByTestId('herodraft-kicked-overlay');
    expect(overlay.parentElement).toBe(region);
    expect(overlay.contains(header)).toBe(false);
    expect(screen.getByTestId('activity-header-stub')).toBe(header);
  });

  it('shows recovery controls before the first state arrives', () => {
    render(
      <MemoryRouter>
        <TooltipProvider>
          <SharedPopoverProvider>
            <HeroDraftModal draftId={fixture.id} open onClose={() => {}} />
          </SharedPopoverProvider>
        </TooltipProvider>
      </MemoryRouter>,
    );
    expect(screen.getByTestId('herodraft-reconnect-inline-btn')).toBeTruthy();
  });
});
