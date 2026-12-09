// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Form } from '~/components/ui/form';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import { ConnectionDmDeliveryTab } from '../ConnectionDmDeliveryTab';
import { testConnection } from '../connectionApi';
import {
  connectionFormValues,
  DM_DELIVERY_KINDS,
  TEST_DIRECTIONS,
  type ConnectionForm,
} from '../connectionSchemas';
import { apiConnection } from './connectionFixtures';

vi.mock('../connectionApi', () => ({ testConnection: vi.fn() }));
const access = makeOrgFeatureAccess({
  viewerPk: 9,
  canUseApiTokens: true,
  dmDeliveryEnabled: true,
});
function setup(
  options: {
    locked?: boolean;
    on?: boolean;
    auth?: 'none' | 'api_key_field';
    readOnly?: boolean;
    dirty?: boolean;
  } = {},
) {
  const saved = apiConnection({
    dm_delivery_enabled: options.on ?? false,
    outbound_base_url: 'https://adapter.example.test',
    outbound_auth: options.auth ?? 'none',
  });
  function Harness() {
    const defaults = connectionFormValues(saved);
    if (options.auth === 'api_key_field')
      defaults.dm.credential_location = 'query';
    const form = useForm<ConnectionForm>({ defaultValues: defaults });
    return (
      <Form {...form}>
        <ConnectionDmDeliveryTab
          form={form}
          saved={saved}
          dirty={options.dirty ?? false}
          readOnly={options.readOnly ?? false}
          orgId={7}
          access={{ ...access, dmDeliveryEnabled: !options.locked }}
        />
      </Form>
    );
  }
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <Harness />
    </QueryClientProvider>,
  );
}
beforeEach(() => vi.clearAllMocks());
describe('ConnectionDmDeliveryTab', () => {
  it('registers DM delivery as a destination-test direction', () => {
    expect(TEST_DIRECTIONS).toContain('dm_delivery');
  });
  it('defaults off with all five kinds, no unsent outcomes, and no nested form', () => {
    const { container } = setup();
    expect(
      screen.getByRole('switch', { name: 'Send DM ledger events' }),
    ).toHaveAttribute('aria-checked', 'false');
    for (const kind of DM_DELIVERY_KINDS)
      expect(
        screen.getByTestId(`api-connection-dm-kind-${kind}`),
      ).toBeChecked();
    expect(screen.getAllByRole('checkbox')).toHaveLength(5);
    for (const label of [
      'Team draft links',
      'Hero draft links',
      'Lobby info',
      'Signup reminders',
      'Signup confirmations',
    ])
      expect(screen.getByText(label)).toBeVisible();
    const unsent = screen.getByRole('switch', {
      name: 'Also report DMs that were not delivered',
    });
    expect(unsent).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(unsent);
    expect(unsent).toHaveAttribute('aria-checked', 'true');
    const kind = screen.getByTestId('api-connection-dm-kind-lobby_info');
    fireEvent.click(kind);
    expect(kind).not.toBeChecked();
    expect(screen.getByTestId('api-connection-dm-path')).toHaveValue(
      '/api/v1/organizations/{org_id}/discord-dms',
    );
    expect(screen.getByTestId('api-connection-dm-query')).toBeVisible();
    expect(screen.getByText(/No message text is included/)).toBeVisible();
    expect(container.querySelector('form')).toBeNull();
  });
  it('explains a locked switch and still permits disabling an enabled direction', () => {
    const view = setup({ locked: true });
    const toggle = screen.getByRole('switch', {
      name: 'Send DM ledger events',
    });
    expect(toggle).toBeDisabled();
    expect(toggle).toHaveAccessibleDescription(/locked/);
    view.unmount();
    setup({ locked: true, on: true });
    const on = screen.getByRole('switch', { name: 'Send DM ledger events' });
    expect(on).toBeEnabled();
    fireEvent.click(on);
    expect(on).toHaveAttribute('aria-checked', 'false');
    expect(on).toBeDisabled();
  });
  it('offers only the Org ID variable in DM query chips and choices', () => {
    setup();
    expect(
      screen.queryByTestId('api-connection-dm-query-chip-game_type'),
    ).toBeNull();
    fireEvent.click(screen.getByTestId('api-connection-dm-query-chip-org_id'));
    Element.prototype.scrollIntoView ??= () => undefined;
    fireEvent.keyDown(screen.getByTestId('api-connection-dm-query-value-0'), {
      key: 'ArrowDown',
    });
    expect(
      screen.getAllByRole('option').map((option) => option.textContent),
    ).toEqual(['Org ID']);
  });
  it('offers only a query credential slot for API-key-field authentication', () => {
    setup({ auth: 'api_key_field' });
    expect(
      screen.getByTestId('api-connection-dm-credential-key'),
    ).toBeVisible();
    Element.prototype.scrollIntoView ??= () => undefined;
    fireEvent.keyDown(
      screen.getByTestId('api-connection-dm-credential-location'),
      { key: 'ArrowDown' },
    );
    expect(screen.getByRole('option', { name: 'A query field' })).toBeVisible();
    expect(screen.queryByRole('option', { name: 'A body field' })).toBeNull();
  });
  it('tests the saved destination with the DM direction', async () => {
    vi.mocked(testConnection).mockResolvedValue('run-1');
    setup();
    fireEvent.click(screen.getByTestId('api-connection-dm-test'));
    await waitFor(() =>
      expect(testConnection).toHaveBeenCalledWith(7, 12, 'dm_delivery'),
    );
  });
  it('requires saving edits before testing and disables read-only fields', () => {
    setup({ readOnly: true, dirty: true });
    expect(screen.getByTestId('api-connection-dm-test')).toBeDisabled();
    expect(screen.getByTestId('api-connection-dm-path')).toBeDisabled();
    for (const checkbox of screen.getAllByRole('checkbox'))
      expect(checkbox).toBeDisabled();
    expect(
      screen.getByRole('switch', {
        name: 'Also report DMs that were not delivered',
      }),
    ).toBeDisabled();
  });
});
