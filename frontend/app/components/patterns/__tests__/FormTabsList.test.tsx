// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Tabs } from '~/components/ui/tabs';
import {
  FormTabsList,
  SectionStatusMark,
  type FormTabItem,
  type SectionStatus,
  type SectionStatusTone,
} from '../FormTabsList';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= vi.fn();

const TONES: [SectionStatusTone, string, string][] = [
  ['on', 'On', 'success'],
  ['off', 'Off', 'muted-foreground'],
  ['locked', 'Locked', 'muted-foreground'],
  ['warning', 'No key', 'warning'],
  ['error', 'Failed', 'destructive'],
];

function renderTabs(tabs: FormTabItem[]) {
  return render(
    <Tabs value={tabs[0].value}>
      <FormTabsList tabs={tabs} testIdPrefix="fixture" />
    </Tabs>,
  );
}

describe('SectionStatusMark', () => {
  it.each(TONES)(
    'renders semantic status and accessible label (%s, full)',
    (tone, label, token) => {
      render(
        <SectionStatusMark
          status={{ tone, label }}
          testId="fixture-tab-general-status"
        />,
      );
      const mark = screen.getByTestId('fixture-tab-general-status');
      expect(mark.getAttribute('data-status')).toBe(tone);
      expect(mark.textContent).toContain(label);
      expect(mark.className).toContain(`text-${token}`);
      for (const svg of mark.querySelectorAll('svg')) {
        expect(svg.getAttribute('aria-hidden')).toBe('true');
      }
      expect(mark.querySelectorAll('svg').length).toBe(
        tone === 'locked' ? 1 : 0,
      );
    },
  );

  it.each(TONES)(
    'renders semantic status and accessible label (%s, compact)',
    (tone, label, token) => {
      render(
        <SectionStatusMark
          status={{ tone, label }}
          compact
          testId="fixture-tab-general-status"
        />,
      );
      const mark = screen.getByTestId('fixture-tab-general-status');
      expect(mark.getAttribute('data-status')).toBe(tone);
      const text = within(mark).getByText(label);
      expect(text.className).toContain('sr-only');
      const dot = mark.querySelector('[data-status-dot]');
      expect(dot?.className).toContain(`bg-${token}`);
      expect(dot?.getAttribute('aria-hidden')).toBe('true');
    },
  );

  it('validation replaces status dot without losing status label', () => {
    render(
      <SectionStatusMark
        status={{ tone: 'on', label: 'On' }}
        compact
        invalid
        testId="fixture-tab-general-status"
      />,
    );
    const mark = screen.getByTestId('fixture-tab-general-status');
    expect(mark.getAttribute('data-status')).toBe('on');
    expect(mark.querySelector('[data-status-dot]')).toBeNull();
    expect(
      within(mark).getAllByRole('img', { name: 'Has errors' }),
    ).toHaveLength(1);
    expect(within(mark).getByText('On')).toBeTruthy();
  });

  it('keeps the full badge label beside a single error indicator', () => {
    render(
      <SectionStatusMark
        status={{ tone: 'off', label: 'Off' }}
        invalid
        testId="fixture-tab-general-status"
      />,
    );
    const mark = screen.getByTestId('fixture-tab-general-status');
    expect(mark.textContent).toContain('Off');
    expect(screen.getAllByRole('img', { name: 'Has errors' })).toHaveLength(1);
  });
});

describe('FormTabsList status', () => {
  it.each(TONES)(
    'renders a compact status dot in the trigger (%s)',
    (tone, label) => {
      renderTabs([
        { value: 'general', label: 'General', status: { tone, label } },
      ]);
      const trigger = screen.getByTestId('fixture-tab-general');
      const mark = within(trigger).getByTestId('fixture-tab-general-status');
      expect(mark.getAttribute('data-status')).toBe(tone);
      expect(mark.querySelector('[data-status-dot]')).toBeTruthy();
      expect(within(mark).getByText(label).className).toContain('sr-only');
    },
  );

  it('shows one error indicator when an item with status is invalid', () => {
    const status: SectionStatus = { tone: 'error', label: 'Failed' };
    renderTabs([{ value: 'general', label: 'General', status, invalid: true }]);
    const trigger = screen.getByTestId('fixture-tab-general');
    expect(
      within(trigger).getAllByRole('img', { name: 'Has errors' }),
    ).toHaveLength(1);
    expect(within(trigger).getByText('Failed')).toBeTruthy();
  });

  it('keeps invalid-only output for items without status', () => {
    renderTabs([{ value: 'general', label: 'General', invalid: true }]);
    const trigger = screen.getByTestId('fixture-tab-general');
    expect(screen.queryByTestId('fixture-tab-general-status')).toBeNull();
    expect(
      within(trigger).getAllByRole('img', { name: 'Has errors' }),
    ).toHaveLength(1);
    expect(trigger.textContent).toBe('General');
  });
});
