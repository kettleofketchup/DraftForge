// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { EventAdminActions } from '../EventAdminActions';
import type { EventType } from '../schemas';
import { event as fixture } from './eventModalFixtures';

function idle() {
  return { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false };
}

const actions = {
  openSignups: idle(),
  startRollCall: idle(),
  reopenSignups: idle(),
  cancelEvent: idle(),
  deleteEvent: idle(),
  completeEvent: idle(),
} as unknown as Parameters<typeof EventAdminActions>[0]['actions'];

function renderActions(canEdit: boolean, state: string) {
  const onEditClick = vi.fn();
  render(
    <TooltipProvider>
      <EventAdminActions
        event={{ ...fixture, state } as EventType}
        actions={actions}
        canEdit={canEdit}
        canDelete={false}
        canComplete={false}
        isOrganizationAdmin={false}
        onEditClick={onEditClick}
        onStartRollCallClick={vi.fn()}
        onReopenSignupsClick={vi.fn()}
        onOpenRollCallClick={vi.fn()}
        onDelete={vi.fn()}
        onCancel={vi.fn()}
        onDeleted={vi.fn()}
        onCompleteConfirmed={vi.fn()}
      />
    </TooltipProvider>,
  );
  return onEditClick;
}

async function openMobileMenu() {
  fireEvent.pointerDown(screen.getByTestId('event-admin-actions-mobile'), {
    button: 0,
    ctrlKey: false,
  });
  return within(await screen.findByTestId('event-admin-actions-mobile-menu'));
}

const STAFF_ACTIONS = [
  ['upcoming', ['Open Signups', 'Cancel']],
  ['signups_open', ['Start Roll Call', 'Cancel']],
  ['roll_call', ['Reopen Signups', 'Open Roll Call', 'Cancel']],
] as const;

describe('EventAdminActions edit', () => {
  it('opens the edit form from the desktop button', () => {
    const onEditClick = renderActions(true, 'signups_open');
    fireEvent.click(screen.getByTestId('event-edit-btn'));
    expect(onEditClick).toHaveBeenCalledOnce();
  });

  it('opens the edit form from the mobile menu', async () => {
    const onEditClick = renderActions(true, 'signups_open');
    const menu = await openMobileMenu();
    fireEvent.click(menu.getByRole('menuitem', { name: 'Edit' }));
    expect(onEditClick).toHaveBeenCalledOnce();
  });

  it.each(STAFF_ACTIONS)(
    'without edit access keeps only the %s actions in both layouts',
    async (state, labels) => {
      renderActions(false, state);
      expect(screen.queryByTestId('event-edit-btn')).toBeNull();
      for (const label of labels) {
        expect(screen.getByText(label)).toBeInTheDocument();
      }

      const menu = await openMobileMenu();
      expect(
        menu.getAllByRole('menuitem').map((item) => item.textContent),
      ).toEqual(labels);
    },
  );

  it('shows no mobile menu when no action is left', () => {
    renderActions(false, 'completed');
    expect(screen.queryByTestId('event-admin-actions-mobile')).toBeNull();
  });
});
