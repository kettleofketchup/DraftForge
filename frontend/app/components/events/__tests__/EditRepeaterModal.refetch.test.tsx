// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { I18nextProvider } from 'react-i18next';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventRepeaterType } from '~/components/api/api';
import { TooltipProvider } from '~/components/ui/tooltip';
import { createI18nInstance } from '~/i18n/config';
import { TestQueryClientProvider } from '~/test/TestQueryClientProvider';
import { baseRepeater, LEGACY_READY_CHECK } from './readyCheckModalFixtures';

const mutateAsync = vi.fn().mockResolvedValue({});
vi.mock('~/hooks/useEvent', () => ({
  useUpdateEventRepeaterMutation: () => ({ mutateAsync, isPending: false }),
}));

const savedPassword = vi.hoisted(() => ({ current: undefined as unknown }));
vi.mock('~/hooks/useLobbyPassword', () => ({
  useRepeaterLobbyPassword: () => ({ data: savedPassword.current }),
}));

// Heavy fields these tests never use.
vi.mock('../form/sections/EventTournamentFields', () => ({
  EventTournamentFields: () => null,
}));
vi.mock('../form/fields/TimezoneField', () => ({ TimezoneField: () => null }));

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

import { EditRepeaterModal } from '../EditRepeaterModal';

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

const modal = (repeater: EventRepeaterType | null, open = true) => (
  <EditRepeaterModal repeater={repeater} open={open} onOpenChange={() => {}} />
);
const renderModal = (repeater: EventRepeaterType | null) =>
  render(modal(repeater), { wrapper: Wrapper });

const nameInput = () => screen.getByTestId('edit-series-name-input');
const passwordInput = () => screen.getByTestId('lobby-password-input');
const type = (input: HTMLElement, value: string) =>
  fireEvent.change(input, { target: { value } });

async function submittedBody() {
  fireEvent.click(screen.getByTestId('form-dialog-submit'));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalled());
  return mutateAsync.mock.calls[0][0];
}

const refetched: EventRepeaterType = {
  ...baseRepeater,
  name: 'Renamed elsewhere',
};

describe('EditRepeaterModal when the series refetches', () => {
  beforeEach(() => {
    mutateAsync.mockClear();
    savedPassword.current = undefined;
  });

  it('keeps typed changes and saves them', async () => {
    const { rerender } = renderModal(baseRepeater);
    type(nameInput(), 'My name');
    rerender(modal(refetched));
    expect(nameInput()).toHaveValue('My name');
    expect(await submittedBody()).toMatchObject({ name: 'My name' });
  });

  it('fills the form when the series arrives after opening', () => {
    const { rerender } = renderModal(null);
    rerender(modal(baseRepeater));
    expect(nameInput()).toHaveValue('Sunday Turbo');
  });

  it('shows the latest series when reopened', () => {
    const { rerender } = renderModal(baseRepeater);
    type(nameInput(), 'Abandoned');
    rerender(modal(refetched));
    rerender(modal(refetched, false));
    rerender(modal(refetched));
    expect(nameInput()).toHaveValue('Renamed elsewhere');
  });

  it('refills for a different series', () => {
    const { rerender } = renderModal(baseRepeater);
    type(nameInput(), 'My name');
    rerender(modal({ ...baseRepeater, id: 8, name: 'Monday Turbo' }));
    expect(nameInput()).toHaveValue('Monday Turbo');
  });

  it('keeps a typed lobby password', async () => {
    savedPassword.current = { mode: 'fixed', password: 'sunday' };
    const fixed: EventRepeaterType = {
      ...baseRepeater,
      dota_lobby_password_mode: 'fixed',
    };
    const { rerender } = renderModal(fixed);
    await waitFor(() => expect(passwordInput()).toHaveValue('sunday'));
    type(passwordInput(), 'typed1');
    rerender(modal({ ...fixed, name: 'Renamed elsewhere' }));
    expect(passwordInput()).toHaveValue('typed1');
  });

  it('prefills the saved lobby password again when reopened', async () => {
    savedPassword.current = { mode: 'fixed', password: 'sunday' };
    const fixed: EventRepeaterType = {
      ...baseRepeater,
      dota_lobby_password_mode: 'fixed',
    };
    const { rerender } = renderModal(fixed);
    type(passwordInput(), 'abandoned');
    rerender(modal(fixed, false));
    rerender(modal(fixed));
    await waitFor(() => expect(passwordInput()).toHaveValue('sunday'));
  });

  it('validates the ready check against the values it was filled with', async () => {
    const legacy: EventRepeaterType = {
      ...baseRepeater,
      ...LEGACY_READY_CHECK,
    };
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
