// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  deleteSeasonTemplate,
  getSeasonNotificationOptions,
  getSeasonTemplates,
} from '../api';
import { TemplatesDialog } from '../components/TemplatesDialog';
import type { SeasonTemplateOut } from '../schemas';
import { CATALOG, notificationConfig, seasonTemplate } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  getSeasonTemplates: vi.fn(),
  getSeasonNotificationOptions: vi.fn(),
  deleteSeasonTemplate: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function renderDialog(templates: SeasonTemplateOut[]) {
  vi.mocked(getSeasonTemplates).mockResolvedValue(templates);
  renderWithClient(
    <TemplatesDialog
      open
      onOpenChange={vi.fn()}
      leagueId={3}
      leagueTimezone="UTC"
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(deleteSeasonTemplate).mockResolvedValue();
  vi.mocked(getSeasonNotificationOptions).mockResolvedValue({
    catalog: CATALOG,
    defaults: notificationConfig(),
  });
});
afterEach(cleanup);

describe('TemplatesDialog', () => {
  it('summarises each template and marks the default', async () => {
    renderDialog([
      seasonTemplate(4, { name: 'Standard swiss', is_default: true }),
      seasonTemplate(5, {
        name: 'Summer short',
        format: 'single_round_robin',
        swiss_rounds: null,
        match_best_of: 1,
        playoff_size: 0,
      }),
    ]);
    const first = await screen.findByTestId('template-row-4');
    expect(first).toHaveTextContent('Swiss, 5 rounds, Bo2, top 4');
    expect(first).toHaveTextContent('Default');
    const second = screen.getByTestId('template-row-5');
    expect(second).toHaveTextContent('Round robin, Bo1');
    expect(second).not.toHaveTextContent('top');
    expect(second).not.toHaveTextContent('Default');
  });

  it('says what each template does with Discord messages', async () => {
    renderDialog([
      seasonTemplate(4, {
        notifications: notificationConfig({}, [
          'season.team_approved',
          'season.result_review',
        ]),
      }),
      seasonTemplate(5, {
        notifications: notificationConfig({ enabled: false }),
      }),
    ]);
    expect(await screen.findByTestId('template-row-4')).toHaveTextContent(
      'Discord messages on, 2 types off',
    );
    expect(screen.getByTestId('template-row-5')).toHaveTextContent(
      /Discord messages off/,
    );
  });

  it('opens the form empty for a new template and filled for an edit', async () => {
    renderDialog([seasonTemplate(4, { name: 'Standard swiss' })]);
    fireEvent.click(await screen.findByTestId('template-edit-4'));
    expect(screen.getByTestId('template-form-name')).toHaveValue(
      'Standard swiss',
    );
    fireEvent.click(screen.getByTestId('modal-cancel-button'));
    await waitFor(() =>
      expect(screen.queryByTestId('template-form-dialog')).toBeNull(),
    );
    fireEvent.click(screen.getByTestId('template-new'));
    expect(screen.getByTestId('template-form-name')).toHaveValue('');
  });

  it('deletes after the name is typed', async () => {
    renderDialog([seasonTemplate(4, { name: 'Standard swiss' })]);
    fireEvent.click(await screen.findByTestId('template-delete-4'));
    expect(
      screen.getByText('Seasons already created from it keep their settings.'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('template-delete-confirm')).toBeDisabled();
    fireEvent.change(screen.getByTestId('template-delete-name'), {
      target: { value: 'Standard swiss' },
    });
    fireEvent.click(screen.getByTestId('template-delete-confirm'));
    await waitFor(() =>
      expect(deleteSeasonTemplate).toHaveBeenCalledWith(3, 4),
    );
    await waitFor(() =>
      expect(screen.queryByTestId('template-delete-confirm')).toBeNull(),
    );
  });

  it('shows the empty and the failed state', async () => {
    renderDialog([]);
    expect(await screen.findByText('No templates yet.')).toBeInTheDocument();
    cleanup();
    vi.mocked(getSeasonTemplates).mockRejectedValue(new Error('boom'));
    renderWithClient(
      <TemplatesDialog
        open
        onOpenChange={vi.fn()}
        leagueId={3}
        leagueTimezone="UTC"
      />,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load the templates.',
    );
  });
});
