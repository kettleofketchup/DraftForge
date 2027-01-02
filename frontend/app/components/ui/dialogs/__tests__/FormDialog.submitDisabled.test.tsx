// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FormDialog } from '../FormDialog';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

afterEach(cleanup);

describe('FormDialog submitDisabled', () => {
  it.each([
    [true, 0],
    [false, 2],
  ])('when %s, the form submits %i times', (submitDisabled, times) => {
    const onSubmit = vi.fn();
    render(
      <FormDialog
        open
        onOpenChange={() => {}}
        title="Guarded"
        onSubmit={onSubmit}
        submitDisabled={submitDisabled}
        submitTestId="save"
        formTestId="form"
      >
        <input data-testid="field" />
      </FormDialog>,
    );
    expect(screen.getByTestId('save')).toHaveProperty(
      'disabled',
      submitDisabled,
    );
    fireEvent.keyDown(screen.getByTestId('field'), { key: 'Enter' });
    fireEvent.submit(screen.getByTestId('form'));
    expect(onSubmit).toHaveBeenCalledTimes(times);
  });
});
