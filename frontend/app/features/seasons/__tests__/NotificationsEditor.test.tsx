// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NotificationsEditor } from '../components/NotificationsEditor';
import type { NotificationCatalogItem, NotificationConfig } from '../schemas';
import { CATALOG, catalogItem, notificationConfig } from './fixtures';

afterEach(cleanup);

const MUTE = 'Members can mute these';
const APPROVED = 'notification-season.team_approved';
const REJECTED = 'notification-season.team_rejected';

function renderEditor({
  value = notificationConfig(),
  catalog = CATALOG,
  readOnly,
  kind = 'season',
}: {
  value?: NotificationConfig;
  catalog?: NotificationCatalogItem[];
  readOnly?: boolean;
  kind?: 'season' | 'template';
} = {}) {
  const onChange = vi.fn();
  function Host() {
    const [draft, setDraft] = useState(value);
    return (
      <NotificationsEditor
        value={draft}
        onChange={(next) => {
          onChange(next);
          setDraft(next);
        }}
        catalog={catalog}
        readOnly={readOnly}
        scope={{ leagueId: 3, kind }}
      />
    );
  }
  render(<Host />);
  return onChange;
}

describe('NotificationsEditor', () => {
  it('shows every message under its group, with no form of its own', () => {
    renderEditor();
    expect(
      screen.getByRole('group', { name: 'Captains need to act' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Updates' })).toBeNull();
    expect(screen.getByLabelText('Result reported')).toBeChecked();
    expect(screen.getByTestId(`${APPROVED}-status`)).toHaveTextContent(
      'DM to the captain',
    );
    expect(document.querySelector('form')).toBeNull();
  });

  it('turns one message off and leaves the others', () => {
    const onChange = renderEditor();
    fireEvent.click(screen.getByTestId(`${APPROVED}-enabled`));
    expect(onChange).toHaveBeenCalledWith(
      notificationConfig({}, ['season.team_approved']),
    );
    expect(screen.getByTestId(`${APPROVED}-status`)).toHaveTextContent('Off');
  });

  it('names what the main switch covers', () => {
    const onChange = renderEditor();
    fireEvent.click(
      screen.getByLabelText('Send Discord messages for this season'),
    );
    expect(onChange).toHaveBeenCalledWith(
      notificationConfig({ enabled: false }),
    );
    expect(screen.getByTestId(`${APPROVED}-enabled`)).toBeDisabled();
    cleanup();
    renderEditor({ kind: 'template' });
    expect(
      screen.getByLabelText(
        'Send Discord messages in seasons created from this template',
      ),
    ).toBeChecked();
  });

  it('opens the text of one message', () => {
    const onChange = renderEditor();
    expect(screen.queryByTestId(`${APPROVED}-text`)).toBeNull();
    const customize = screen.getByTestId(`${APPROVED}-customize`);
    expect(customize).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(customize);
    expect(customize).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByTestId(`${REJECTED}-text`)).toBeNull();
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: 'Welcome' },
    });
    const sent = onChange.mock.calls[0][0] as NotificationConfig;
    expect(sent.messages![0].custom_text).toBe('Welcome');
    expect(sent.messages!.slice(1)).toEqual(
      notificationConfig().messages!.slice(1),
    );
  });

  it('never hides text that blocks saving', () => {
    const value = notificationConfig();
    value.messages![0].custom_text = '{nickname}';
    renderEditor({ value });
    fireEvent.click(screen.getByTestId(`${APPROVED}-customize`));
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.change(screen.getByTestId(`${APPROVED}-text`), {
      target: { value: '{team}' },
    });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByTestId(`${APPROVED}-text`)).toBeInTheDocument();
  });

  it('offers nothing to customize without options', () => {
    renderEditor({
      catalog: [catalogItem('season.team_approved', { options: [] })],
    });
    expect(screen.queryByTestId(`${APPROVED}-customize`)).toBeNull();
  });

  it('says members can mute on the heading when the whole group is mutable', () => {
    renderEditor({
      catalog: CATALOG.map((item) => ({
        ...item,
        group: 'season_updates' as const,
        mutable: true,
      })),
    });
    expect(screen.getAllByText(MUTE)).toHaveLength(1);
    expect(screen.getByTestId(`${APPROVED}-row`)).not.toHaveTextContent(
      'can mute',
    );
  });

  it('says it on the rows when only some types are mutable', () => {
    renderEditor({
      catalog: [
        catalogItem('season.team_approved', { mutable: true }),
        catalogItem('season.team_rejected'),
      ],
    });
    expect(screen.queryByText(MUTE)).toBeNull();
    expect(screen.getByTestId(`${APPROVED}-row`)).toHaveTextContent(
      'Members can mute this',
    );
    expect(screen.getByTestId(`${REJECTED}-row`)).not.toHaveTextContent(
      'can mute',
    );
  });

  it('says nothing when no type is mutable', () => {
    renderEditor();
    expect(screen.queryByText(/can mute/)).toBeNull();
  });

  it('shows the text but changes nothing when read-only', () => {
    renderEditor({ readOnly: true });
    expect(screen.getByTestId('notifications-enabled')).toBeDisabled();
    expect(screen.getByTestId(`${APPROVED}-enabled`)).toBeDisabled();
    fireEvent.click(screen.getByTestId(`${APPROVED}-customize`));
    expect(screen.getByTestId(`${APPROVED}-text`)).toBeDisabled();
  });
});
