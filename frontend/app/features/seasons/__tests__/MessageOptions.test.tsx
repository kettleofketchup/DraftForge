// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MessageOptions } from '../components/MessageOptions';
import type { OptionKey } from '../notificationRules';
import { catalogItem } from './fixtures';

afterEach(cleanup);

const KEY = 'season.result_review';
const TEXT = `notification-${KEY}-text`;

function renderOptions(custom_text = '', options: OptionKey[] = ['text']) {
  const onChange = vi.fn();
  const message = {
    key: KEY,
    enabled: true,
    custom_text,
    recipients: null,
  } as const;
  render(
    <MessageOptions
      message={message}
      spec={catalogItem(KEY, { options })}
      onChange={onChange}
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
});
