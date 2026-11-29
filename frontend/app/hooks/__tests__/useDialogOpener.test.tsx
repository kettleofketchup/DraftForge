// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import { FormDialog } from '~/components/ui/dialogs/FormDialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useDialogOpener } from '../useDialogOpener';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function FormHost() {
  const [open, setOpen] = useState(false);
  const opener = useDialogOpener(open);
  return (
    <TooltipProvider>
      <button {...opener()} onClick={() => setOpen(true)}>
        Edit
      </button>
      <FormDialog
        open={open}
        onOpenChange={setOpen}
        title="Edit thing"
        onSubmit={() => setOpen(false)}
      >
        <input aria-label="Name" />
      </FormDialog>
    </TooltipProvider>
  );
}

function ConfirmHost() {
  const [open, setOpen] = useState(false);
  const opener = useDialogOpener(open);
  return (
    <TooltipProvider>
      <button {...opener()} onClick={() => setOpen(true)}>
        Delete
      </button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Delete thing?"
        description="Gone for good."
        onConfirm={() => setOpen(false)}
      />
    </TooltipProvider>
  );
}

function MenuItemHost() {
  const [open, setOpen] = useState(false);
  const opener = useDialogOpener(open);
  return (
    <TooltipProvider>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button>Actions</button>
        </DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem {...opener()} onClick={() => setOpen(true)}>
            Restart
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Restart?"
        description="Picks are cleared."
        onConfirm={() => setOpen(false)}
      />
    </TooltipProvider>
  );
}

const ROWS = ['alpha', 'beta'];

function RowsHost() {
  const [editing, setEditing] = useState<string | null>(null);
  const opener = useDialogOpener(editing !== null);
  return (
    <TooltipProvider>
      {ROWS.map((row) => (
        <button
          key={row}
          {...opener(editing === row)}
          onClick={() => setEditing(row)}
        >
          Edit {row}
        </button>
      ))}
      <FormDialog
        open={editing !== null}
        onOpenChange={(o) => !o && setEditing(null)}
        title="Edit row"
        onSubmit={() => setEditing(null)}
      >
        <input aria-label="Row" />
      </FormDialog>
    </TooltipProvider>
  );
}

describe('useDialogOpener', () => {
  it('announces a dialog and tracks aria-expanded', async () => {
    const user = userEvent.setup();
    render(<FormHost />);
    const button = screen.getByRole('button', { name: 'Edit' });
    expect(button).toHaveAttribute('aria-haspopup', 'dialog');
    expect(button).toHaveAttribute('aria-expanded', 'false');

    await user.click(button);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(button).toHaveAttribute('aria-expanded', 'true');

    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(button).toHaveAttribute('aria-expanded', 'false');
  });

  it('returns focus to the opener when a FormDialog closes', async () => {
    const user = userEvent.setup();
    render(<FormHost />);
    const button = screen.getByRole('button', { name: 'Edit' });
    await user.click(button);
    await screen.findByRole('dialog');
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(button).toHaveFocus());
  });

  it('returns focus to the opener when a ConfirmDialog closes', async () => {
    const user = userEvent.setup();
    render(<ConfirmHost />);
    const button = screen.getByRole('button', { name: 'Delete' });
    await user.click(button);
    await screen.findByRole('alertdialog');
    await user.keyboard('{Escape}');
    await waitFor(() => expect(button).toHaveFocus());
  });

  it('marks only the row that opened the dialog and returns focus to it', async () => {
    const user = userEvent.setup();
    render(<RowsHost />);
    const alpha = screen.getByRole('button', { name: 'Edit alpha' });
    const beta = screen.getByRole('button', { name: 'Edit beta' });

    await user.click(beta);
    await screen.findByRole('dialog');
    expect(beta).toHaveAttribute('aria-expanded', 'true');
    expect(alpha).toHaveAttribute('aria-expanded', 'false');

    await user.keyboard('{Escape}');
    await waitFor(() => expect(beta).toHaveFocus());
  });

  it('returns focus to the menu trigger when opened from a menu item', async () => {
    const user = userEvent.setup();
    render(<MenuItemHost />);
    const trigger = screen.getByRole('button', { name: 'Actions' });
    await user.click(trigger);
    const item = await screen.findByRole('menuitem', { name: 'Restart' });
    expect(item).toHaveAttribute('aria-haspopup', 'dialog');
    await user.click(item);
    await screen.findByRole('alertdialog');
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('supports menu popups', () => {
    function MenuHost() {
      const opener = useDialogOpener(false, 'menu');
      return <button {...opener()}>More</button>;
    }
    render(<MenuHost />);
    expect(screen.getByRole('button', { name: 'More' })).toHaveAttribute(
      'aria-haspopup',
      'menu',
    );
  });
});
