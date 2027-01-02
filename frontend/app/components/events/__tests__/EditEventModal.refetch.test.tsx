// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { I18nextProvider } from 'react-i18next';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { createI18nInstance } from '~/i18n/config';
import { TestQueryClientProvider } from '~/test/TestQueryClientProvider';
import type { EventType } from '../schemas';
import { baseEvent, LEGACY_READY_CHECK } from './readyCheckModalFixtures';

const mutateAsync = vi.fn().mockResolvedValue({});
vi.mock('~/hooks/useEvent', () => ({
  useUpdateEventMutation: () => ({ mutateAsync, isPending: false }),
}));

const savedPassword = vi.hoisted(() => ({ current: undefined as unknown }));
vi.mock('~/hooks/useLobbyPassword', () => ({
  useEventLobbyPassword: () => ({ data: savedPassword.current }),
  useRegenerateEventLobbyPassword: () => ({
    mutateAsync: vi.fn(),
    isPending: false,
  }),
}));

vi.mock('~/components/league/LeagueCombobox', () => ({
  LeagueCombobox: () => null,
}));

// Heavy fields these tests never use; rendering them timed tests out under load.
vi.mock('../form/sections/EventTournamentFields', () => ({
  EventTournamentFields: () => null,
}));
vi.mock('../form/fields/TimezoneField', () => ({ TimezoneField: () => null }));

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { EditEventModal } from '../EditEventModal';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function Wrapper({ children }: { children: React.ReactNode }) {
  return (
    <TestQueryClientProvider>
      <I18nextProvider i18n={createI18nInstance('en')}>
        <TooltipProvider>{children}</TooltipProvider>
      </I18nextProvider>
    </TestQueryClientProvider>
  );
}

const modal = (event: EventType | null, open = true) => (
  <EditEventModal event={event} open={open} onOpenChange={() => {}} />
);
const renderModal = (event: EventType | null) =>
  render(modal(event), { wrapper: Wrapper });

const nameInput = () => screen.getByTestId('edit-event-name-input');
const passwordInput = () => screen.getByTestId('lobby-password-input');
const type = (input: HTMLElement, value: string) =>
  fireEvent.change(input, { target: { value } });

async function submittedBody() {
  fireEvent.click(screen.getByTestId('form-dialog-submit'));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalled());
  return mutateAsync.mock.calls[0][0];
}

const refetched: EventType = { ...baseEvent, name: 'Renamed elsewhere' };

describe('EditEventModal when the event refetches', () => {
  beforeEach(() => {
    mutateAsync.mockClear();
    savedPassword.current = undefined;
  });

  it('keeps typed changes and saves them', async () => {
    const { rerender } = renderModal(baseEvent);
    type(nameInput(), 'My name');
    rerender(modal(refetched));
    expect(nameInput()).toHaveValue('My name');
    expect(await submittedBody()).toMatchObject({ name: 'My name' });
  });

  it('fills the form when the event arrives after opening', () => {
    const { rerender } = renderModal(null);
    rerender(modal(baseEvent));
    expect(nameInput()).toHaveValue('Night 4');
  });

  it('shows the latest event when reopened', () => {
    const { rerender } = renderModal(baseEvent);
    type(nameInput(), 'Abandoned');
    rerender(modal(refetched));
    rerender(modal(refetched, false));
    rerender(modal(refetched));
    expect(nameInput()).toHaveValue('Renamed elsewhere');
  });

  it('refills for a different event', () => {
    const { rerender } = renderModal(baseEvent);
    type(nameInput(), 'My name');
    rerender(modal({ ...baseEvent, id: 12, name: 'Night 5' }));
    expect(nameInput()).toHaveValue('Night 5');
  });

  it('keeps a typed lobby password', async () => {
    savedPassword.current = { mode: 'fixed', password: 'night4' };
    const fixed: EventType = {
      ...baseEvent,
      dota_lobby_password_mode: 'fixed',
    };
    const { rerender } = renderModal(fixed);
    await waitFor(() => expect(passwordInput()).toHaveValue('night4'));
    type(passwordInput(), 'typed1');
    rerender(modal({ ...fixed, name: 'Renamed elsewhere' }));
    expect(passwordInput()).toHaveValue('typed1');
  });

  it('validates the ready check against the values it was filled with', async () => {
    const legacy: EventType = { ...baseEvent, ...LEGACY_READY_CHECK };
    const { rerender } = renderModal(legacy);
    type(nameInput(), 'My name');
    rerender(modal({ ...legacy, roll_call_enabled: false }));
    expect(await submittedBody()).toMatchObject({
      name: 'My name',
      roll_call_enabled: true,
      auto_confirm: true,
    });
  });
});
