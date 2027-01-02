// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MessageOptions } from '../components/MessageOptions';
import type { OptionKey } from '../notificationRules';
import { catalogItem, messageConfig } from './fixtures';

afterEach(cleanup);

const discord = {
  linked: true,
  defaultChannelId: null,
  loadChannels: async () => [],
  loadRoles: async () => [],
};

const KEY = 'season.result_review';
const TEXT = `notification-${KEY}-text`;

function renderOptions(custom_text = '', options: OptionKey[] = ['text']) {
  const onChange = vi.fn();
  const message = messageConfig(KEY, { custom_text });
  render(
    <MessageOptions
      message={message}
      spec={catalogItem(KEY, { options })}
      onChange={onChange}
      discord={discord}
    />,
  );
  return { onChange, message };
}

describe('MessageOptions', () => {
  it('edits the text and lists the placeholders', () => {
    const { onChange, message } = renderOptions();
    const box = screen.getByLabelText('Your text');
    expect(box).toHaveAttribute('maxlength', '500');
    expect(box).toHaveAccessibleDescription(
      /\{season\} \{league\} \{match\} \{match_time\} \{round\}/,
    );
    fireEvent.change(box, { target: { value: 'Hi {season}' } });
    expect(onChange).toHaveBeenCalledWith({
      ...message,
      custom_text: 'Hi {season}',
    });
  });

  it('shows why the text cannot be used', () => {
    renderOptions('Hi {nickname}');
    expect(screen.getByRole('alert')).toHaveTextContent(
      '{nickname} cannot be used in this message.',
    );
    expect(screen.getByTestId(TEXT)).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByTestId(TEXT)).toHaveAccessibleDescription(
      /^\{nickname\} cannot be used in this message\. Use: \{season\}/,
    );
  });

  it('renders only the options the message supports', () => {
    renderOptions('', []);
    expect(screen.queryByTestId(TEXT)).toBeNull();
    cleanup();
    renderOptions();
    expect(screen.queryByText('Send to')).toBeNull();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('chooses who gets the message', () => {
    const { onChange, message } = renderOptions('', ['recipients']);
    const group = screen.getByRole('radiogroup', { name: 'Send to' });
    expect(group).toBeInTheDocument();
    expect(screen.getByLabelText('Whole roster')).toBeChecked();
    fireEvent.click(
      screen.getByTestId(`notification-${KEY}-recipients-captains`),
    );
    expect(onChange).toHaveBeenCalledWith({
      ...message,
      recipients: 'captains',
    });
  });

  it('has no lead times unless the message supports them', () => {
    renderOptions('', ['recipients', 'text']);
    expect(screen.queryByText('When')).toBeNull();
  });
});

describe('lead times', () => {
  const REMINDER = 'season.match_reminder';
  const lead = (minutes: number) =>
    screen.getByTestId(`notification-${REMINDER}-lead-${minutes}`);

  function renderLeads(lead_minutes: number[] | null, readOnly = false) {
    const onChange = vi.fn();
    const message = messageConfig(REMINDER, { lead_minutes });
    render(
      <MessageOptions
        message={message}
        spec={catalogItem(REMINDER)}
        onChange={onChange}
        readOnly={readOnly}
        discord={discord}
      />,
    );
    return (leads: number[]) =>
      expect(onChange).toHaveBeenLastCalledWith({
        ...message,
        lead_minutes: leads,
      });
  }

  it('adds and removes a time, longest first', () => {
    const expectLeads = renderLeads([1440, 60]);
    expect(screen.getByRole('group', { name: 'When' })).toBeInTheDocument();
    expect(lead(1440)).toHaveAttribute('aria-pressed', 'true');
    expect(lead(180)).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(lead(180));
    expectLeads([1440, 180, 60]);
    fireEvent.click(lead(1440));
    expectLeads([60]);
  });

  it('offers no fourth time', () => {
    renderLeads([1440, 180, 60]);
    expect(lead(15)).toBeDisabled();
    expect(lead(60)).toBeEnabled();
  });

  it('keeps the last time, so a reminder always has one', () => {
    renderLeads([1440]);
    expect(lead(1440)).toBeDisabled();
    expect(lead(60)).toBeEnabled();
  });

  it('shows and keeps a stored time that is not a preset', () => {
    const expectLeads = renderLeads([2880]);
    expect(lead(2880)).toHaveTextContent('2 days');
    expect(lead(2880)).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(lead(60));
    expectLeads([2880, 60]);
  });

  it('cannot be changed when read-only', () => {
    renderLeads([1440, 60], true);
    for (const minutes of [1440, 180, 60, 15])
      expect(lead(minutes)).toBeDisabled();
  });
});
