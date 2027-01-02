// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createSeason,
  getSeasonNotificationOptions,
  getSeasonTemplates,
} from '../api';
import { SeasonFormDialog } from '../components/SeasonFormDialog';
import type { SeasonTemplateOut } from '../schemas';
import {
  CATALOG,
  notificationConfig,
  seasonDetail,
  seasonTemplate,
} from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  createSeason: vi.fn(),
  updateSeason: vi.fn(),
  getSeasonTemplates: vi.fn(),
  getSeasonNotificationOptions: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= vi.fn();
Element.prototype.hasPointerCapture ??= vi.fn(() => false);

const standard = seasonTemplate(4, { name: 'Standard swiss' });
const short = seasonTemplate(5, {
  name: 'Summer short',
  format: 'single_round_robin',
  swiss_rounds: null,
  roster_max: 6,
  timezone: 'UTC',
});

function renderForm(
  templates: SeasonTemplateOut[] | Promise<SeasonTemplateOut[]>,
) {
  vi.mocked(getSeasonTemplates).mockReturnValue(Promise.resolve(templates));
  renderWithClient(
    <SeasonFormDialog
      open
      onOpenChange={vi.fn()}
      mode={{ kind: 'create', leagueId: 3, leagueTimezone: 'America/New_York' }}
    />,
  );
}

async function picker() {
  const trigger = await screen.findByTestId('season-form-template');
  await waitFor(() => expect(trigger).toBeEnabled());
  return trigger;
}
const input = (name: string) => screen.getByTestId(`season-form-${name}`);

async function open() {
  fireEvent.keyDown(await picker(), { key: 'Enter' });
  return screen.findByRole('listbox');
}

async function choose(name: string) {
  const list = await open();
  fireEvent.keyDown(within(list).getByRole('option', { name }), {
    key: 'Enter',
  });
}

function type(name: string, value: string) {
  fireEvent.change(input(name), { target: { value } });
}

async function submitted() {
  await waitFor(() => expect(input('submit')).toBeEnabled());
  fireEvent.click(input('submit'));
  await waitFor(() => expect(createSeason).toHaveBeenCalled());
  return vi.mocked(createSeason).mock.calls[0][1];
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(createSeason).mockResolvedValue(seasonDetail({ pk: 9 }));
  vi.mocked(getSeasonNotificationOptions).mockResolvedValue({
    catalog: CATALOG,
    defaults: notificationConfig(),
  });
});
afterEach(cleanup);

describe('Start from', () => {
  it('is absent when the league has no templates', async () => {
    renderForm([]);
    await waitFor(() =>
      expect(screen.queryByTestId('season-form-template')).toBeNull(),
    );
    expect(input('roster_max')).toHaveValue(7);
    const body = await submitted();
    expect('template_id' in body).toBe(false);
  });

  it('lists the built-in defaults and every template', async () => {
    renderForm([standard, short]);
    expect(await picker()).toHaveTextContent('Built-in defaults');
    const options = within(await open()).getAllByRole('option');
    expect(options.map((o) => o.textContent)).toEqual([
      'Built-in defaults',
      'Standard swiss',
      'Summer short',
    ]);
  });

  it('preselects the default template and creates the season from it', async () => {
    renderForm([{ ...standard, is_default: true }, short]);
    await waitFor(async () =>
      expect(await picker()).toHaveTextContent('Standard swiss (default)'),
    );
    expect(input('roster_max')).toHaveValue(9);
    const body = await submitted();
    expect(body).toMatchObject({
      template_id: 4,
      format: 'swiss',
      swiss_rounds: 5,
      match_time: '20:30:00',
      timezone: 'Europe/Berlin',
    });
    expect('tiebreakers' in body).toBe(false);
  });

  it('creates from the built-in defaults when they are chosen over the default', async () => {
    renderForm([{ ...standard, is_default: true }]);
    await waitFor(() => expect(input('roster_max')).toHaveValue(9));
    await choose('Built-in defaults');
    expect(screen.queryByTestId('season-form-replace')).toBeNull();
    const body = await submitted();
    expect('template_id' in body).toBe(false);
    expect(body).toMatchObject({
      roster_max: 7,
      format: 'single_round_robin',
      timezone: 'America/New_York',
    });
  });

  it('fills the rules and leaves the name, description and dates as typed', async () => {
    renderForm([standard, short]);
    await picker();
    type('name', 'Winter');
    fireEvent.change(screen.getByLabelText('Description'), {
      target: { value: 'Cold' },
    });
    type('season_starts_at', '2027-01-10T19:00');
    await choose('Standard swiss');
    await waitFor(() => expect(input('roster_max')).toHaveValue(9));
    expect(input('swiss_rounds')).toHaveValue(5);
    expect(input('name')).toHaveValue('Winter');
    expect(screen.getByLabelText('Description')).toHaveValue('Cold');
    expect(input('season_starts_at')).toHaveValue('2027-01-10T19:00');
  });

  it('asks before replacing edited rules', async () => {
    renderForm([standard, short]);
    await choose('Standard swiss');
    await waitFor(() => expect(input('roster_max')).toHaveValue(9));
    type('roster_max', '8');

    await choose('Summer short');
    fireEvent.click(await screen.findByTestId('season-form-replace-cancel'));
    await waitFor(() =>
      expect(screen.queryByTestId('season-form-replace')).toBeNull(),
    );
    expect(input('roster_max')).toHaveValue(8);
    expect(await picker()).toHaveTextContent('Standard swiss');

    await choose('Summer short');
    fireEvent.click(await screen.findByTestId('season-form-replace-confirm'));
    await waitFor(() => expect(input('roster_max')).toHaveValue(6));
    expect(await picker()).toHaveTextContent('Summer short');
  });

  it('keeps rules edited before the templates load', async () => {
    let load: (rows: SeasonTemplateOut[]) => void = () => {};
    renderForm(
      new Promise((resolve) => {
        load = resolve;
      }),
    );
    type('roster_max', '8');
    load([{ ...standard, is_default: true }]);
    expect(await picker()).toHaveTextContent('Built-in defaults');
    expect(input('roster_max')).toHaveValue(8);
  });

  it('cannot create the season until the templates load', async () => {
    let load: (rows: SeasonTemplateOut[]) => void = () => {};
    renderForm(
      new Promise((resolve) => {
        load = resolve;
      }),
    );
    expect(screen.getByLabelText('Start from')).toBeDisabled();
    expect(screen.getByLabelText('Start from')).toHaveTextContent('Loading...');
    expect(input('submit')).toBeDisabled();
    load([{ ...standard, is_default: true }]);
    expect(await submitted()).toMatchObject({ template_id: 4, roster_max: 9 });
  });

  it('says what a failed load means and applies the default after a retry', async () => {
    vi.mocked(getSeasonTemplates).mockRejectedValueOnce(new Error('503'));
    renderForm([{ ...standard, is_default: true }]);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load the templates. The season will start from the built-in defaults.',
    );
    expect(screen.queryByTestId('season-form-template')).toBeNull();
    expect(input('submit')).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await picker()).toHaveTextContent('Standard swiss (default)');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(await submitted()).toMatchObject({ template_id: 4, roster_max: 9 });
  });

  it('creates from the built-in defaults after a failed load', async () => {
    vi.mocked(getSeasonTemplates).mockRejectedValueOnce(new Error('503'));
    renderForm([{ ...standard, is_default: true }]);
    await screen.findByRole('alert');
    const body = await submitted();
    expect('template_id' in body).toBe(false);
    expect(body.roster_max).toBe(7);
  });
});

describe('the Discord messages line', () => {
  const line = () => screen.findByTestId('season-form-notifications-line');

  it('sums up the chosen template', async () => {
    renderForm([
      {
        ...standard,
        is_default: true,
        notifications: notificationConfig({}, [
          'season.team_approved',
          'season.team_rejected',
        ]),
      },
    ]);
    await waitFor(async () =>
      expect((await line()).textContent).toBe(
        'Discord messages: on, 2 types off (from "Standard swiss"). Change them after creating the season.',
      ),
    );
  });

  it('warns when the template has them off', async () => {
    renderForm([
      {
        ...standard,
        is_default: true,
        notifications: notificationConfig({ enabled: false }),
      },
    ]);
    await waitFor(async () =>
      expect((await line()).textContent).toBe(
        'Discord messages are off in this template. This season will send nothing until you turn them on.',
      ),
    );
  });

  it('sums up the defaults without a template', async () => {
    renderForm([]);
    expect((await line()).textContent).toBe(
      'Discord messages: on. Change them after creating the season.',
    );
  });
});
