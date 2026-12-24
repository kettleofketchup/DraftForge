// @vitest-environment jsdom
import { zodResolver } from '@hookform/resolvers/zod';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { Form } from '~/components/ui/form';
import {
  ROSTER_CONFIG_DEFAULTS,
  type RosterConfigFields,
  rosterConfigSchema,
} from '../rosterConfig';

vi.mock('~/hooks/useGateMetrics', () => ({
  useGateMetrics: () => ({
    data: [
      { key: 'dota_mmr_effective', label: 'Dota MMR', default_unit: 'mmr' },
      {
        key: 'dota_battle_cup_tier',
        label: 'Battle cup',
        default_unit: 'tier',
      },
    ],
  }),
}));
vi.mock('../DiscordRolePicker', () => ({ DiscordRolePicker: () => null }));

import { RosterConfigSection } from '../RosterConfigSection';

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

function Harness({
  initial,
  onSubmit,
}: {
  initial?: Partial<RosterConfigFields>;
  onSubmit: (values: RosterConfigFields) => void;
}) {
  const form = useForm<RosterConfigFields>({
    resolver: zodResolver(rosterConfigSchema),
    defaultValues: { ...ROSTER_CONFIG_DEFAULTS, ...initial },
  });
  return (
    <Form {...form}>
      <form onSubmit={form.handleSubmit(onSubmit)}>
        <RosterConfigSection control={form.control} organizationId={1} />
        <button type="submit">save</button>
      </form>
    </Form>
  );
}

function setup(initial?: Partial<RosterConfigFields>) {
  const onSubmit = vi.fn();
  render(<Harness initial={initial} onSubmit={onSubmit} />);
  return onSubmit;
}

const byId = (id: string) => screen.getByTestId(id);
const save = () => fireEvent.click(screen.getByText('save'));
const typeNumber = (id: string, value: string) => {
  fireEvent.change(byId(id), { target: { value } });
  fireEvent.blur(byId(id));
};
function choose(trigger: string, option: string) {
  fireEvent.pointerDown(byId(trigger), {
    button: 0,
    ctrlKey: false,
    pointerType: 'mouse',
  });
  fireEvent.click(screen.getByTestId(option));
}

describe('RosterConfigSection', () => {
  it('keeps a null template while Single roster is selected', async () => {
    const onSubmit = setup({ max_players: 12 });
    expect(byId('roster-mode-single')).toHaveAttribute('data-state', 'checked');
    save();
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      roster_template: null,
      max_players: 12,
    });
  });

  it('switches to custom rosters seeded from max players and back', async () => {
    const onSubmit = setup({ max_players: 12 });
    fireEvent.click(byId('roster-mode-custom'));
    expect(await screen.findByTestId('roster-0-name')).toHaveValue('Main');
    expect(byId('roster-0-capacity')).toHaveValue(12);
    expect(byId('roster-max-players-input')).toHaveAttribute('readonly');

    fireEvent.click(byId('roster-add'));
    typeNumber('roster-1-capacity', '8');
    expect(byId('roster-max-players-input')).toHaveValue('20');

    fireEvent.click(byId('roster-mode-single'));
    await waitFor(() =>
      expect(screen.queryByTestId('roster-0')).not.toBeInTheDocument(),
    );
    expect(byId('roster-max-players-input')).toHaveValue(20);
    save();
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      roster_template: null,
      max_players: 20,
    });
  });

  it('adds, reorders and removes rosters', async () => {
    const onSubmit = setup();
    fireEvent.click(byId('roster-mode-custom'));
    fireEvent.click(await screen.findByTestId('roster-add'));
    fireEvent.change(byId('roster-1-name'), { target: { value: 'Low' } });
    fireEvent.click(byId('roster-add'));
    expect(byId('roster-0-up')).toBeDisabled();
    expect(byId('roster-2-down')).toBeDisabled();

    fireEvent.click(byId('roster-1-up'));
    expect(byId('roster-0-name')).toHaveValue('Low');
    expect(byId('roster-1-name')).toHaveValue('Main');

    fireEvent.click(byId('roster-2-remove'));
    save();
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    const rosters = onSubmit.mock.calls[0][0].roster_template.rosters;
    expect(rosters.map((r: { key: string }) => r.key)).toEqual([
      'roster-2',
      'main',
    ]);
  });

  it('blocks seats over capacity at the capacity input', async () => {
    const onSubmit = setup({ max_players: 2 });
    fireEvent.click(byId('roster-mode-custom'));
    fireEvent.click(await screen.findByTestId('roster-0-seat-add'));
    typeNumber('roster-0-seat-0-count', '3');
    expect(byId('roster-0-seat-total')).toHaveTextContent(
      'Special seats: 3 of 2',
    );
    save();
    expect(
      await screen.findByText('Special seats (3) exceed capacity (2).'),
    ).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('requires a role on priority seats and offers role filling only there', async () => {
    const onSubmit = setup();
    fireEvent.click(byId('roster-mode-custom'));
    fireEvent.click(await screen.findByTestId('roster-0-seat-add'));
    expect(screen.queryByTestId('roster-0-seat-0-fill-mode')).toBeNull();
    choose('roster-0-seat-0-kind', 'roster-0-seat-0-kind-priority');
    expect(byId('roster-0-seat-0-fill-mode')).toBeInTheDocument();
    save();
    expect(
      await screen.findByText('Priority seats need a role.'),
    ).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('adds a gate with the first metric and its unit, and checks bounds', async () => {
    const onSubmit = setup();
    fireEvent.click(byId('roster-mode-custom'));
    fireEvent.click(await screen.findByTestId('roster-0-gate-add'));
    expect(byId('roster-0-gate-0-unit')).toHaveValue('mmr');
    save();
    expect(
      await screen.findByText('Set a gate min or max.'),
    ).toBeInTheDocument();

    typeNumber('roster-0-gate-0-min', '5000');
    typeNumber('roster-0-gate-0-max', '4000');
    save();
    expect(
      await screen.findByText('Gate min must not exceed max.'),
    ).toBeInTheDocument();

    typeNumber('roster-0-gate-0-max', '6000');
    fireEvent.change(byId('roster-0-gate-0-unit'), { target: { value: '' } });
    choose(
      'roster-0-gate-0-metric',
      'roster-0-gate-0-metric-dota_battle_cup_tier',
    );
    expect(byId('roster-0-gate-0-unit')).toHaveValue('tier');
    save();
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(
      onSubmit.mock.calls[0][0].roster_template.rosters[0].gates[0],
    ).toMatchObject({
      metric: 'dota_battle_cup_tier',
      unit: 'tier',
      min: 5000,
      max: 6000,
    });
  });
});
