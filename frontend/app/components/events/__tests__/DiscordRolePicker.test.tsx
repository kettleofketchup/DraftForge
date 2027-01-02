// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getDiscordRoles, type DiscordRole } from '~/components/api/api';
import { DiscordRolePicker } from '../DiscordRolePicker';

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getDiscordRoles: vi.fn(),
}));

const role = (id: string, name: string, position: number): DiscordRole => ({
  id,
  name,
  color: 0,
  mentionable: true,
  position,
});
const ROLES = [role('1', 'Players', 1), role('2', 'Casters', 2)];

beforeEach(() => vi.mocked(getDiscordRoles).mockReset());
afterEach(cleanup);

async function open() {
  await waitFor(() => expect(screen.getByTestId('roles')).toBeEnabled());
  fireEvent.click(screen.getByTestId('roles'));
}
const choose = (name: string) =>
  fireEvent.click(
    screen.getByRole('button', { name: new RegExp(`^@${name}`) }),
  );

describe('DiscordRolePicker', () => {
  it('loads the roles of an organization and adds to the choice', async () => {
    vi.mocked(getDiscordRoles).mockResolvedValue(ROLES);
    const onChange = vi.fn();
    render(
      <DiscordRolePicker
        organizationId={7}
        value={['1']}
        onChange={onChange}
        data-testid="roles"
      />,
    );
    await open();
    expect(getDiscordRoles).toHaveBeenCalledWith(7, false);
    choose('Casters');
    expect(onChange).toHaveBeenCalledWith(['1', '2']);
  });

  it('loads from a loader without an organization and leaves its list alone', async () => {
    const list = [...ROLES];
    const loader = vi.fn().mockResolvedValue(list);
    render(
      <DiscordRolePicker
        loader={loader}
        value={[]}
        onChange={vi.fn()}
        data-testid="roles"
      />,
    );
    await open();
    expect(loader.mock.calls).toEqual([[false]]);
    expect(list).toEqual(ROLES);
    await act(async () => fireEvent.click(screen.getByTitle('Refresh roles')));
    expect(loader).toHaveBeenLastCalledWith(true);
    expect(getDiscordRoles).not.toHaveBeenCalled();
  });

  it('opens inside the dialog around it', async () => {
    render(
      <div role="dialog">
        <DiscordRolePicker
          loader={vi.fn().mockResolvedValue(ROLES)}
          value={[]}
          onChange={vi.fn()}
          data-testid="roles"
        />
      </div>,
    );
    await open();
    const option = screen.getByRole('button', { name: /^@Casters/ });
    expect(
      option.closest('[data-slot="popover-content"]')?.parentElement
        ?.parentElement,
    ).toHaveAttribute('role', 'dialog');
  });

  describe('single', () => {
    async function renderSingle(value: string[]) {
      const onChange = vi.fn();
      render(
        <DiscordRolePicker
          loader={vi.fn().mockResolvedValue(ROLES)}
          value={value}
          onChange={onChange}
          single
          data-testid="roles"
        />,
      );
      await waitFor(() => expect(screen.getByTestId('roles')).toBeEnabled());
      return onChange;
    }

    it('replaces the role and closes', async () => {
      const onChange = await renderSingle(['1']);
      await open();
      choose('Casters');
      expect(onChange).toHaveBeenCalledWith(['2']);
      await waitFor(() =>
        expect(screen.queryByRole('button', { name: /^@Casters/ })).toBeNull(),
      );
    });

    it('clears the role when it is chosen again', async () => {
      const onChange = await renderSingle(['1']);
      await open();
      fireEvent.click(screen.getByRole('button', { name: /^@Players.+/ }));
      expect(onChange).toHaveBeenCalledWith([]);
    });

    it('shows and can clear a role that is no longer offered', async () => {
      const onChange = await renderSingle(['9']);
      expect(screen.getByTestId('roles')).toHaveTextContent('Unknown role');
      fireEvent.click(screen.getByTestId('roles-clear'));
      expect(onChange).toHaveBeenCalledWith([]);
    });
  });
});
