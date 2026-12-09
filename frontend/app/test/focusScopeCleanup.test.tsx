// @vitest-environment jsdom
import { render } from '@testing-library/react';
import { afterAll, expect, it, vi } from 'vitest';
import { Dialog, DialogContent, DialogTitle } from '~/components/ui/dialog';

const onCloseAutoFocus = vi.fn();

it('leaves an open focus scope for the shared cleanup hook', () => {
  render(
    <Dialog open>
      <DialogContent
        onCloseAutoFocus={onCloseAutoFocus}
        aria-describedby={undefined}
      >
        <DialogTitle>Focus cleanup</DialogTitle>
      </DialogContent>
    </Dialog>,
  );
  expect(onCloseAutoFocus).not.toHaveBeenCalled();
});

afterAll(() => {
  // This callback must finish before Vitest restores the Node DOM constructors.
  expect(onCloseAutoFocus).toHaveBeenCalledOnce();
  expect(document.querySelector('[role="dialog"]')).toBeNull();
});
