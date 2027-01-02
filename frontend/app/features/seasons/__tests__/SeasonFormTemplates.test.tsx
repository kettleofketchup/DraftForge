// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createSeason, getSeasonTemplates } from '../api';
import { SeasonFormDialog } from '../components/SeasonFormDialog';
import type { SeasonTemplateOut } from '../schemas';
import { seasonDetail, seasonTemplate } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  createSeason: vi.fn(),
  updateSeason: vi.fn(),
  getSeasonTemplates: vi.fn(),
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

const picker = () => screen.findByTestId('season-form-template');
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
  fireEvent.click(screen.getByTestId('season-form-submit'));
  await waitFor(() => expect(createSeason).toHaveBeenCalled());
  return vi.mocked(createSeason).mock.calls[0][1];
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(createSeason).mockResolvedValue(seasonDetail({ pk: 9 }));
});
afterEach(cleanup);

describe('Start from', () => {
  it('is absent when the league has no templates', async () => {
    renderForm([]);
    await waitFor(() => expect(getSeasonTemplates).toHaveBeenCalled());
    await waitFor(() => expect(input('roster_max')).toHaveValue(7));
    expect(screen.queryByTestId('season-form-template')).toBeNull();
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
});
