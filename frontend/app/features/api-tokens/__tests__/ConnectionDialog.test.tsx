// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { OrgFeatureAccess } from '~/features/org-features';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import { ConnectionDialog } from '../ConnectionDialog';
import { listApiTokens } from '../api';
import {
  createConnection,
  getConnection,
  getPromotionStream,
  issueConnectionKey,
  listConnectionDeliveries,
  listConnectionRuns,
  revokeConnectionKey,
  setPromotionBinding,
  updateConnection,
} from '../connectionApi';
import { connectionKeys } from '../connectionQueryKeys';
import type { ApiConnection } from '../connectionSchemas';
import {
  RAW_KEY,
  apiConnection,
  browserStorageText,
  clearBrowserStorage,
  connectionCredential,
} from './connectionFixtures';

vi.mock('../connectionApi', () => ({
  archiveConnection: vi.fn(),
  createConnection: vi.fn(),
  getConnection: vi.fn(),
  getConnectionRun: vi.fn(),
  getPromotionStream: vi.fn(),
  issueConnectionKey: vi.fn(),
  listConnectionDeliveries: vi.fn(),
  listConnectionRuns: vi.fn(),
  listConnections: vi.fn(),
  revokeConnectionKey: vi.fn(),
  setPromotionBinding: vi.fn(),
  updateConnection: vi.fn(),
}));
vi.mock('../api', () => ({
  createApiToken: vi.fn(),
  getApiLimits: vi.fn(),
  getApiUsage: vi.fn(),
  listApiTokens: vi.fn(),
  putApiLimits: vi.fn(),
  revokeApiToken: vi.fn(),
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

const ORG = 7;
const fullAccess = makeOrgFeatureAccess({
  viewerPk: 9,
  mmrSyncEnabled: true,
  canUseMmrSync: true,
  promotionEnabled: true,
  canUseApiTokens: true,
});
const promotionOnly = makeOrgFeatureAccess({
  viewerPk: 9,
  promotionEnabled: true,
  canUseApiTokens: true,
});

interface Props {
  access?: OrgFeatureAccess;
  orgId?: number;
  connectionId?: number | null;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  onCreated?: (id: number) => void;
  onDirtyChange?: (dirty: boolean) => void;
}

function setup(initial: Props = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const hostSubmit = vi.fn((e: { preventDefault: () => void }) =>
    e.preventDefault(),
  );
  const handlers = {
    onOpenChange: initial.onOpenChange ?? vi.fn(),
    onCreated: initial.onCreated ?? vi.fn(),
    onDirtyChange: initial.onDirtyChange ?? vi.fn(),
  };
  const view = (p: Props): ReactNode => (
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <form onSubmit={hostSubmit} data-testid="host-form">
          <ConnectionDialog
            orgId={p.orgId ?? ORG}
            access={p.access ?? fullAccess}
            connectionId={p.connectionId === undefined ? 12 : p.connectionId}
            open={p.open ?? true}
            {...handlers}
          />
        </form>
      </TooltipProvider>
    </QueryClientProvider>
  );
  let props = initial;
  const result = render(view(props));
  const rerender = (next: Props) => {
    props = { ...props, ...next };
    result.rerender(view(props));
  };
  return { client, hostSubmit, rerender, ...handlers };
}

function cacheText(client: QueryClient): string {
  return JSON.stringify([
    client
      .getQueryCache()
      .getAll()
      .map((q) => [q.queryKey, q.state.data]),
    client
      .getMutationCache()
      .getAll()
      .map((m) => [m.state.data, m.state.variables]),
  ]);
}

function openTab(name: string) {
  const tab = screen.getByTestId(`api-connection-tab-${name}`);
  fireEvent.mouseDown(tab, { button: 0 });
  fireEvent.click(tab);
}

function issuing(row: ApiConnection) {
  vi.mocked(issueConnectionKey).mockImplementation(
    async (_org, _id, _opts, onSecret) => {
      onSecret({ id: 31, prefix: 'feedbeef', token: RAW_KEY });
      return row;
    },
  );
}

beforeEach(() => {
  vi.mocked(listApiTokens).mockResolvedValue([]);
  vi.mocked(listConnectionRuns).mockResolvedValue({
    items: [],
    next_cursor: null,
  });
  vi.mocked(listConnectionDeliveries).mockResolvedValue({
    counts: { pending: 0, retry: 0, paused: 0, in_flight: 0 },
    reasons: { paused: {} },
    items: [],
    next_cursor: null,
  });
  vi.mocked(getPromotionStream).mockResolvedValue({
    source: 'none',
    adopted: false,
    connection_id: null,
    guild_id: '42',
    events: [],
    transport: 'none',
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  clearBrowserStorage();
});

const keyed = apiConnection({
  inbound_enabled: true,
  operations: ['mmr:read'],
  inbound_credentials: [connectionCredential()],
});

describe('ConnectionDialog', () => {
  it('saves DM controls through the parent editor without a nested form', async () => {
    const row = apiConnection({
      outbound_base_url: 'https://adapter.example.test',
    });
    vi.mocked(getConnection).mockResolvedValue(row);
    vi.mocked(updateConnection).mockResolvedValue(row);
    const { hostSubmit } = setup({
      access: { ...fullAccess, dmDeliveryEnabled: true },
    });
    await screen.findByTestId('api-connection-name');
    openTab('dm_delivery');
    fireEvent.click(screen.getByTestId('api-connection-dm-delivery-enabled'));
    fireEvent.change(screen.getByTestId('api-connection-dm-path'), {
      target: { value: '/dms/{org_id}' },
    });
    fireEvent.click(screen.getByTestId('api-connection-dm-include-unsent'));
    fireEvent.click(screen.getByTestId('api-connection-dm-kind-lobby_info'));
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(updateConnection).toHaveBeenCalledWith(
        ORG,
        12,
        expect.objectContaining({
          config_version: row.config_version,
          dm_delivery_enabled: true,
          dm_delivery_config: expect.objectContaining({
            path: '/dms/{org_id}',
            include_unsent: true,
            kinds: expect.not.arrayContaining(['lobby_info']),
          }),
        }),
      ),
    );
    expect(document.querySelectorAll('form')).toHaveLength(1);
    expect(hostSubmit).not.toHaveBeenCalled();
  });

  it('marks invalid DM settings and keeps the shared destination error visible', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup({ access: { ...fullAccess, dmDeliveryEnabled: true } });
    await screen.findByTestId('api-connection-name');
    openTab('dm_delivery');
    fireEvent.click(screen.getByTestId('api-connection-dm-delivery-enabled'));
    fireEvent.change(screen.getByTestId('api-connection-dm-path'), {
      target: { value: 'https://wrong.example/dms' },
    });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(
        screen.getByTestId('api-connection-tab-dm_delivery'),
      ).toHaveAttribute('data-invalid', 'true'),
    );
    expect(screen.getByTestId('api-connection-tab-general')).toHaveAttribute(
      'data-invalid',
      'true',
    );
    openTab('general');
    expect(
      screen.getByText(
        'Enter the destination before turning on an outbound direction.',
      ),
    ).toBeVisible();
    expect(updateConnection).not.toHaveBeenCalled();
  });

  it('invalid save selects and focuses the first owning section', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup();
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: '' } });
    openTab('inbound');
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-name')).toHaveFocus(),
    );
    expect(screen.getByTestId('api-connection-name')).toHaveAttribute(
      'aria-invalid',
      'true',
    );
    expect(screen.getByTestId('api-connection-tab-general')).toHaveAttribute(
      'data-state',
      'active',
    );
  });

  it('hidden pull validation reveals a sticky repair panel', async () => {
    const row = apiConnection({
      outbound_auth: 'bearer',
      outbound_base_url: 'https://ratings.example',
    });
    row.mmr_pull_config = { ...row.mmr_pull_config, path: '/ratings' };
    vi.mocked(getConnection).mockResolvedValue(row);
    vi.mocked(updateConnection).mockImplementation(async (_org, _id, patch) =>
      apiConnection({ ...row, ...patch, config_version: 2 }),
    );
    setup({ access: promotionOnly });
    await screen.findByTestId('api-connection-name');
    expect(screen.queryByTestId('api-connection-tab-pull')).toBeNull();
    fireEvent.click(screen.getByTestId('api-connection-auth'));
    fireEvent.click(
      screen.getByRole('option', { name: 'API key query or body field' }),
    );
    fireEvent.click(screen.getByTestId('api-connection-save'));
    const slot = await screen.findByTestId(
      'api-connection-pull-credential-location',
    );
    await waitFor(() => expect(slot).toHaveFocus());
    expect(slot).toHaveAttribute('aria-invalid', 'true');
    expect(
      screen.getByTestId('api-connection-tab-pull-status'),
    ).toHaveAttribute('data-status', 'locked');
    fireEvent.click(slot);
    fireEvent.click(screen.getByRole('option', { name: 'A query field' }));
    fireEvent.change(screen.getByTestId('api-connection-pull-credential-key'), {
      target: { value: 'api_key' },
    });
    openTab('general');
    openTab('pull');
    expect(
      screen.getByTestId('api-connection-pull-credential-key'),
    ).toHaveValue('api_key');
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-save')).toBeDisabled(),
    );
    expect(screen.getByTestId('api-connection-tab-pull')).toBeVisible();
  });

  it('shared game errors mark push and pull and reveal multiple invalid sections together', async () => {
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ game_type: 1.5 }),
    );
    setup({ access: promotionOnly });
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Changed' } });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-tab-push')).toHaveAttribute(
        'data-state',
        'active',
      ),
    );
    for (const section of ['push', 'pull']) {
      expect(
        within(
          screen.getByTestId(`api-connection-tab-${section}`),
        ).getByLabelText('Has errors'),
      ).toBeInTheDocument();
    }
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-game-type')).toHaveFocus(),
    );
  });

  it('focuses the section heading with an error summary when no invalid control is focusable', async () => {
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({
        promotion_push_enabled: true,
        outbound_base_url: 'https://ratings.example',
      }),
    );
    setup({ access: { ...fullAccess, promotionEnabled: false } });
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Changed' } });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    const heading = await screen.findByRole('heading', {
      name: 'Promotion push',
    });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(heading).toHaveAttribute('tabindex', '-1');
    expect(heading).toHaveAccessibleDescription(
      /Promotion push needs bearer authentication/,
    );
    expect(
      screen.getByTestId('api-connection-section-errors'),
    ).toHaveTextContent('Promotion push needs bearer authentication.');
  });

  it('keeps server errors global without revealing unrelated sections', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    vi.mocked(updateConnection).mockRejectedValue(
      new Error('Save unavailable'),
    );
    setup({ access: promotionOnly });
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Changed' } });
    openTab('inbound');
    fireEvent.click(screen.getByTestId('api-connection-save'));
    expect(await screen.findByTestId('api-connection-error')).toHaveAttribute(
      'role',
      'alert',
    );
    expect(screen.getByTestId('api-connection-tab-inbound')).toHaveAttribute(
      'data-state',
      'active',
    );
    expect(screen.queryByTestId('api-connection-tab-push')).toBeNull();
    expect(screen.queryByTestId('api-connection-tab-pull')).toBeNull();
  });

  it.each(['navigation', 'close'] as const)(
    'cancels invalid focus after %s',
    async (change) => {
      vi.mocked(getConnection).mockResolvedValue(apiConnection());
      const { rerender } = setup();
      const name = await screen.findByTestId('api-connection-name');
      fireEvent.change(name, { target: { value: '' } });
      openTab('inbound');
      const scheduled = new Map<number, FrameRequestCallback>();
      let nextId = 0;
      const raf = vi
        .spyOn(globalThis, 'requestAnimationFrame')
        .mockImplementation((callback) => {
          scheduled.set(++nextId, callback);
          return nextId;
        });
      const caf = vi
        .spyOn(globalThis, 'cancelAnimationFrame')
        .mockImplementation((id) => {
          scheduled.delete(id);
        });
      try {
        fireEvent.click(screen.getByTestId('api-connection-save'));
        await waitFor(() =>
          expect(
            screen.getByTestId('api-connection-tab-general'),
          ).toHaveAttribute('data-state', 'active'),
        );
        if (change === 'close') rerender({ open: false });
        else openTab('inbound');
        expect(scheduled.size).toBe(0);
        await act(async () => {
          for (const callback of scheduled.values()) callback(0);
        });
        expect(screen.queryByTestId('api-connection-name')).toBeNull();
        if (change === 'navigation') {
          expect(
            screen.getByTestId('api-connection-tab-inbound'),
          ).toHaveAttribute('data-state', 'active');
        }
      } finally {
        raf.mockRestore();
        caf.mockRestore();
      }
    },
  );

  it('renders wide grouped applicable navigation without a form', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup();
    await screen.findByTestId('api-connection-name');
    const dialog = screen.getByTestId('api-connection-dialog');
    expect(dialog).toHaveClass(
      'overflow-hidden',
      'sm:h-[80vh]',
      'sm:max-h-[80vh]',
      'sm:w-[80vw]',
      'sm:max-w-[80vw]',
      '2xl:max-w-7xl',
    );
    expect(dialog).not.toHaveClass(
      'sm:max-w-lg',
      'sm:max-w-2xl',
      'sm:h-auto',
      'max-w-[calc(100%-2rem)]',
    );
    expect(dialog.querySelector('form')).toBeNull();
    expect(screen.queryByTestId('api-connection-search')).toBeNull();
    expect(
      screen.getByRole('tablist', { name: 'Connection sections' }),
    ).toBeVisible();
    for (const group of ['Connection', 'Directions', 'Activity']) {
      expect(screen.getByRole('group', { name: group })).toBeVisible();
    }
    expect(screen.getByTestId('api-connection-sidebar')).toBeVisible();
    expect(
      screen.getByTestId('api-connection-sidebar').parentElement,
    ).toHaveStyle({ '--sidebar-width': '13rem' });
    for (const [value, label] of [
      ['inbound', 'Inbound access'],
      ['promotion', 'Promotion push'],
      ['runs', 'Run history'],
      ['recovery', 'Delivery recovery'],
    ]) {
      expect(
        screen.getByTestId(`api-connection-tab-${value}`),
      ).toHaveTextContent(label);
    }
    expect(
      screen.getByTestId('api-connection-tab-general-status'),
    ).toHaveAttribute('data-status', 'off');
    expect(
      screen.getByText(
        'Save applies the connection settings. Key actions, tests, recovery and event bindings take effect immediately.',
      ),
    ).toBeVisible();
    const body = screen.getByTestId('api-connection-body');
    expect(body).toHaveClass('flex-1', 'min-h-0', 'overflow-hidden');
    expect(body).not.toHaveClass('sm:max-h-[60vh]', 'sm:flex-none');
    expect(body.contains(screen.getByTestId('api-connection-save'))).toBe(
      false,
    );
  });

  it.each([
    [
      'full',
      fullAccess,
      {},
      false,
      ['push', 'pull', 'promotion', 'runs', 'recovery'],
    ],
    ['MMR locked', promotionOnly, {}, false, ['promotion', 'runs', 'recovery']],
    [
      'promotion locked',
      { ...fullAccess, promotionEnabled: false },
      {},
      false,
      ['push', 'pull', 'runs', 'recovery'],
    ],
    [
      'stream owner',
      { ...fullAccess, promotionEnabled: false },
      { promotion_stream: true },
      false,
      ['push', 'pull', 'promotion', 'runs', 'recovery'],
    ],
    ['create', fullAccess, {}, true, ['push', 'pull', 'promotion']],
  ] as const)(
    'shows applicable sections for %s',
    async (_label, access, row, creating, shown) => {
      vi.mocked(getConnection).mockResolvedValue(apiConnection(row));
      setup({ access, connectionId: creating ? null : 12 });
      await screen.findByTestId('api-connection-name');
      for (const value of ['push', 'pull', 'promotion', 'runs', 'recovery']) {
        await waitFor(() =>
          expect(
            Boolean(screen.queryByTestId(`api-connection-tab-${value}`)),
          ).toBe(shown.some((item) => item === value)),
        );
      }
      if ('promotion_stream' in row && row.promotion_stream) {
        expect(
          screen.getByTestId('api-connection-tab-promotion-status'),
        ).toHaveAttribute('data-status', 'locked');
      }
    },
  );

  it.each([
    ['inbound', 'Inbound access'],
    ['push', 'MMR push'],
    ['pull', 'MMR pull'],
    ['promotion', 'Promotion push'],
  ])(
    'names the %s panel consistently with its navigation',
    async (value, heading) => {
      vi.mocked(getConnection).mockResolvedValue(apiConnection());
      setup();
      await screen.findByTestId('api-connection-name');
      openTab(value);
      expect(screen.getByRole('heading', { name: heading })).toBeVisible();
    },
  );

  it('keeps enabled saved direction visible when draft disables it', async () => {
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ mmr_push_enabled: true }),
    );
    setup();
    await screen.findByTestId('api-connection-name');
    openTab('push');
    fireEvent.click(screen.getByTestId('api-connection-mmr-push-enabled'));
    expect(screen.getByTestId('api-connection-tab-push')).toHaveAttribute(
      'data-state',
      'active',
    );
    expect(
      screen.getByTestId('api-connection-tab-push-status'),
    ).toHaveAttribute('data-status', 'off');
  });

  it('names the recovery panel consistently with its navigation', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup();
    await screen.findByTestId('api-connection-name');
    openTab('recovery');
    expect(
      screen.getByRole('heading', { name: 'Delivery recovery' }),
    ).toBeVisible();
  });

  it('access change locks retained direction', async () => {
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ mmr_push_enabled: true }),
    );
    const { rerender } = setup();
    await screen.findByTestId('api-connection-name');
    openTab('push');
    rerender({ access: promotionOnly });
    expect(screen.getByTestId('api-connection-tab-push')).toHaveAttribute(
      'data-state',
      'active',
    );
    expect(
      screen.getByTestId('api-connection-tab-push-status'),
    ).toHaveAttribute('data-status', 'locked');
    expect(
      screen.getByTestId('api-connection-mmr-push-enabled-locked'),
    ).toBeVisible();
  });

  it('loading and error render safely', async () => {
    vi.mocked(getConnection).mockImplementation(() => new Promise(() => {}));
    const { client } = setup();
    expect(screen.getByTestId('api-connection-save')).toBeDisabled();
    expect(screen.queryByTestId('api-connection-name')).toBeNull();
    act(() => {
      client
        .getQueryCache()
        .find({ queryKey: connectionKeys.detail(ORG, 9, 12) })
        ?.setState({
          status: 'error',
          error: Object.assign(new Error('Unavailable'), {
            response: { data: { detail: 'Unavailable' } },
          }),
          fetchStatus: 'idle',
        });
    });
    expect(await screen.findByRole('alert')).toHaveTextContent(/unavailable/i);
    expect(screen.getByTestId('api-connection-save')).toBeDisabled();
  });
  it('test_create_save_issue_show_once_rotate_revoke', async () => {
    vi.mocked(createConnection).mockResolvedValue(apiConnection());
    const { client, rerender, onCreated } = setup({ connectionId: null });
    const name = await screen.findByTestId('api-connection-name');
    expect(screen.getByTestId('api-connection-enabled')).toHaveAttribute(
      'aria-checked',
      'false',
    );
    fireEvent.change(name, { target: { value: 'Ratings service' } });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(createConnection).toHaveBeenCalledWith(ORG, {
        name: 'Ratings service',
      }),
    );
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(12));

    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ inbound_enabled: true, operations: ['mmr:read'] }),
    );
    rerender({ connectionId: 12 });
    await screen.findByTestId('api-connection-name');
    openTab('inbound');
    issuing(keyed);
    const issue = await screen.findByTestId('api-connection-key-issue');
    await waitFor(() => expect(issue).toBeEnabled());
    fireEvent.click(issue);
    const secret = await screen.findByTestId('api-connection-key-secret');
    expect(secret).toHaveTextContent(RAW_KEY);
    expect(cacheText(client)).not.toContain(RAW_KEY);
    fireEvent.click(screen.getByText('Done'));
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-key-secret')).toBeNull(),
    );
    expect(document.body.textContent).not.toContain(RAW_KEY);

    await screen.findByTestId('api-connection-key-prefix');
    fireEvent.click(screen.getByTestId('api-connection-key-rotate'));
    const rotateDialog = await screen.findByRole('alertdialog');
    expect(rotateDialog).toHaveTextContent(/stops working immediately/i);
    fireEvent.click(screen.getByTestId('api-connection-rotate-confirm'));
    await waitFor(() =>
      expect(issueConnectionKey).toHaveBeenLastCalledWith(
        ORG,
        12,
        { rotate: true },
        expect.any(Function),
      ),
    );
    fireEvent.click(await screen.findByText('Done'));

    vi.mocked(revokeConnectionKey).mockResolvedValue(
      apiConnection({ inbound_enabled: true, operations: ['mmr:read'] }),
    );
    fireEvent.click(screen.getByTestId('api-connection-key-revoke'));
    const revokeDialog = await screen.findByRole('alertdialog');
    expect(revokeDialog).toHaveTextContent(/outbound/i);
    fireEvent.click(screen.getByTestId('api-connection-revoke-confirm'));
    await waitFor(() =>
      expect(revokeConnectionKey).toHaveBeenCalledWith(ORG, 12),
    );
    expect(cacheText(client)).not.toContain(RAW_KEY);
    expect(browserStorageText()).not.toContain(RAW_KEY);
  });

  it('test_promotion_only_org_can_manage', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    vi.mocked(updateConnection).mockResolvedValue(
      apiConnection({
        config_version: 2,
        inbound_enabled: true,
        operations: ['promotion:write'],
      }),
    );
    setup({ access: promotionOnly });
    await screen.findByTestId('api-connection-name');
    openTab('inbound');
    expect(screen.getByTestId('api-connection-op-mmr:read')).toBeDisabled();
    expect(
      screen.getByTestId('api-connection-op-mmr:read-locked'),
    ).toHaveTextContent(/locked/i);
    const write = screen.getByTestId('api-connection-op-promotion:write');
    expect(write).toBeEnabled();
    expect(write).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(write);
    fireEvent.click(screen.getByTestId('api-connection-inbound-enabled'));
    expect(screen.getByTestId('api-connection-key-hint')).toHaveTextContent(
      /save/i,
    );
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(updateConnection).toHaveBeenCalledWith(ORG, 12, {
        config_version: 1,
        inbound_enabled: true,
        operations: ['promotion:write'],
      }),
    );
  });

  it('test_host_form_enter_cannot_submit', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    vi.mocked(updateConnection).mockResolvedValue(
      apiConnection({ config_version: 2, name: 'x' }),
    );
    const { hostSubmit } = setup();
    const dialog = await screen.findByTestId('api-connection-dialog');
    const name = await screen.findByTestId('api-connection-name');
    expect(dialog.querySelector('form')).toBeNull();
    expect(screen.getByTestId('host-form').contains(dialog)).toBe(false);
    fireEvent.change(name, { target: { value: 'x' } });
    const enter = fireEvent.keyDown(name, { key: 'Enter' });
    expect(enter).toBe(false);
    expect(updateConnection).not.toHaveBeenCalled();
    for (const button of within(dialog).getAllByRole('button')) {
      expect(button.getAttribute('type')).toBe('button');
    }
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() => expect(updateConnection).toHaveBeenCalledTimes(1));
    expect(hostSubmit).not.toHaveBeenCalled();
  });

  it('does not flag its own in-flight save as someone else’s', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    vi.mocked(updateConnection).mockResolvedValue(
      apiConnection({ config_version: 2, name: 'Renamed' }),
    );
    setup();
    const name = await screen.findByTestId('api-connection-name');
    await waitFor(() => expect(listApiTokens).toHaveBeenCalled());
    // Hold the post-save key refetch so the save stays pending after the
    // saved row is already cached.
    vi.mocked(listApiTokens).mockImplementation(() => new Promise(() => {}));
    fireEvent.change(name, { target: { value: 'Renamed' } });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() => expect(updateConnection).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(listApiTokens).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('api-connection-conflict')).toBeNull();
  });

  it('test_secret_cleared_on_close_org_and_viewer_change', async () => {
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({
        inbound_enabled: true,
        operations: ['mmr:read'],
        outbound_base_url: 'https://ratings.example',
        outbound_auth: 'bearer',
        credential_present: true,
        inbound_credentials: [connectionCredential()],
      }),
    );
    issuing(keyed);
    const { client, rerender, onOpenChange } = setup();
    await screen.findByTestId('api-connection-name');
    expect(
      screen.getByTestId('api-connection-credential-status'),
    ).toHaveTextContent(/stored/i);
    fireEvent.click(screen.getByTestId('api-connection-credential-replace'));
    const credential = screen.getByTestId('api-connection-credential');
    expect(credential).toHaveValue('');
    expect(credential).toHaveAttribute('type', 'password');
    fireEvent.change(credential, { target: { value: 'outbound-secret' } });
    expect(cacheText(client)).not.toContain('outbound-secret');

    fireEvent.click(screen.getByTestId('api-connection-cancel'));
    fireEvent.click(
      await screen.findByTestId('api-connection-discard-confirm'),
    );
    expect(onOpenChange).toHaveBeenCalledWith(false);
    rerender({ open: false });
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-dialog')).toBeNull(),
    );
    rerender({ open: true });
    await screen.findByTestId('api-connection-name');
    expect(screen.queryByTestId('api-connection-credential')).toBeNull();
    expect(document.body.textContent).not.toContain('outbound-secret');

    openTab('inbound');
    fireEvent.click(await screen.findByTestId('api-connection-key-rotate'));
    fireEvent.click(screen.getByTestId('api-connection-rotate-confirm'));
    await screen.findByTestId('api-connection-key-secret');
    rerender({ access: makeOrgFeatureAccess({ ...fullAccess, viewerPk: 10 }) });
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-key-secret')).toBeNull(),
    );
    expect(document.body.textContent).not.toContain(RAW_KEY);

    rerender({ access: fullAccess });
    await screen.findByTestId('api-connection-name');
    openTab('inbound');
    fireEvent.click(await screen.findByTestId('api-connection-key-rotate'));
    fireEvent.click(screen.getByTestId('api-connection-rotate-confirm'));
    await screen.findByTestId('api-connection-key-secret');
    rerender({ orgId: ORG + 1 });
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-key-secret')).toBeNull(),
    );
    expect(document.body.textContent).not.toContain(RAW_KEY);
    expect(cacheText(client)).not.toContain(RAW_KEY);
  });

  it('guards close and keeps tab switches for unsaved event bindings', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    vi.mocked(getPromotionStream).mockResolvedValue({
      source: 'none',
      adopted: false,
      connection_id: null,
      guild_id: '42',
      events: [],
      transport: 'none',
    });
    const { onDirtyChange, onOpenChange } = setup();
    await screen.findByTestId('api-connection-name');
    openTab('promotion');
    fireEvent.click(await screen.findByTestId('api-connection-binding-add'));
    fireEvent.change(screen.getByTestId('api-connection-binding-event-0'), {
      target: { value: '5' },
    });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    expect(screen.getByTestId('api-connection-save')).toBeDisabled();

    openTab('general');
    openTab('promotion');
    expect(screen.getByTestId('api-connection-binding-event-0')).toHaveValue(
      '5',
    );

    fireEvent.click(screen.getByTestId('api-connection-cancel'));
    expect(
      await screen.findByTestId('api-connection-discard-confirm'),
    ).toBeVisible();
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it('binding draft survives a promotion-only feature lock and re-unlock refetch', async () => {
    const row = apiConnection({ promotion_stream: true });
    const stream = {
      source: 'connection' as const,
      adopted: true,
      connection_id: 12,
      guild_id: '42',
      events: [{ event_id: '5', occasion_id: '10', effective_at: null }],
      transport: 'held' as const,
    };
    vi.mocked(getConnection).mockResolvedValue(row);
    vi.mocked(getPromotionStream).mockResolvedValue(stream);
    const { rerender, onDirtyChange, onOpenChange } = setup();
    await screen.findByTestId('api-connection-name');
    const body = screen.getByTestId('api-connection-body');
    openTab('promotion');
    fireEvent.change(
      await screen.findByTestId('api-connection-binding-occasion-0'),
      {
        target: { value: '99' },
      },
    );
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    expect(screen.getByTestId('api-connection-save')).toBeDisabled();

    rerender({ access: { ...fullAccess, promotionEnabled: false } });
    expect(
      screen.getByText('Promotion is locked for this organization.'),
    ).toBeVisible();
    expect(
      screen.getByText(
        'Unsaved event bindings are kept until promotion is available again.',
      ),
    ).toBeVisible();
    expect(
      screen.getByTestId('api-connection-promotion-events'),
    ).toHaveTextContent('Event 5 → occasion 99');
    expect(screen.queryByTestId('api-connection-binding-save')).toBeNull();
    expect(screen.queryByTestId('api-connection-binding-add')).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Remove binding 1' }),
    ).toBeNull();
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    fireEvent.keyDown(screen.getByTestId('api-connection-dialog'), {
      key: 'Escape',
    });
    expect(
      await screen.findByTestId('api-connection-discard-confirm'),
    ).toBeVisible();
    fireEvent.click(screen.getByTestId('api-connection-discard-cancel'));
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(setPromotionBinding).not.toHaveBeenCalled();

    // A fresh server snapshot on re-unlock must not replace the local draft.
    vi.mocked(getPromotionStream).mockResolvedValue({
      ...stream,
      events: [{ event_id: '5', occasion_id: '20', effective_at: null }],
    });
    rerender({ access: fullAccess });
    await waitFor(() => expect(getPromotionStream).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(
        screen.getByTestId('api-connection-binding-occasion-0'),
      ).toHaveValue('99'),
    );
    expect(screen.getByTestId('api-connection-body')).toBe(body);
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    fireEvent.click(screen.getByTestId('api-connection-cancel'));
    expect(
      await screen.findByTestId('api-connection-discard-confirm'),
    ).toBeVisible();
  });

  it('blocks a stale binding draft until the latest server bindings are loaded', async () => {
    const stream = {
      source: 'connection' as const,
      adopted: true,
      connection_id: 12,
      guild_id: '42',
      events: [{ event_id: '5', occasion_id: '70', effective_at: null }],
      transport: 'held' as const,
    };
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ promotion_stream: true }),
    );
    vi.mocked(getPromotionStream).mockResolvedValue(stream);
    const { client, onDirtyChange } = setup();
    await screen.findByTestId('api-connection-name');
    openTab('promotion');
    fireEvent.change(
      await screen.findByTestId('api-connection-binding-occasion-0'),
      {
        target: { value: '71' },
      },
    );
    act(() =>
      client.setQueryData(connectionKeys.promotionStream(ORG, 9), {
        ...stream,
        events: [{ event_id: '5', occasion_id: '80', effective_at: null }],
      }),
    );
    expect(
      await screen.findByTestId('api-connection-binding-conflict'),
    ).toHaveTextContent('Someone else changed the event bindings');
    expect(screen.getByTestId('api-connection-binding-occasion-0')).toHaveValue(
      '71',
    );
    expect(screen.getByTestId('api-connection-binding-save')).toBeDisabled();
    fireEvent.click(screen.getByTestId('api-connection-binding-save'));
    expect(setPromotionBinding).not.toHaveBeenCalled();
    fireEvent.click(
      screen.getByRole('button', { name: 'Load latest bindings' }),
    );
    expect(screen.getByTestId('api-connection-binding-occasion-0')).toHaveValue(
      '80',
    );
    expect(screen.queryByTestId('api-connection-binding-conflict')).toBeNull();
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false));
    expect(screen.getByTestId('api-connection-binding-save')).toBeEnabled();
  });

  it('a successful binding save clears the draft and follows the server', async () => {
    const saved = {
      source: 'connection' as const,
      adopted: true,
      connection_id: 12,
      guild_id: '42',
      events: [{ event_id: '5', occasion_id: '70', effective_at: null }],
      transport: 'held' as const,
    };
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ promotion_stream: true }),
    );
    vi.mocked(getPromotionStream).mockResolvedValue({ ...saved, events: [] });
    vi.mocked(setPromotionBinding).mockResolvedValue(saved);
    const { onDirtyChange } = setup();
    await screen.findByTestId('api-connection-name');
    openTab('promotion');
    fireEvent.click(await screen.findByTestId('api-connection-binding-add'));
    fireEvent.change(screen.getByTestId('api-connection-binding-event-0'), {
      target: { value: '5' },
    });
    fireEvent.change(screen.getByTestId('api-connection-binding-occasion-0'), {
      target: { value: '70' },
    });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    fireEvent.click(screen.getByTestId('api-connection-binding-save'));
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false));
    expect(screen.getByTestId('api-connection-binding-occasion-0')).toHaveValue(
      '70',
    );
    expect(screen.getByTestId('api-connection-cancel')).toHaveTextContent(
      'Close',
    );
  });

  it.each(['loading', 'error', 'readOnly'] as const)(
    'binding draft survives the promotion %s branch',
    async (branch) => {
      const row = apiConnection({ promotion_stream: true });
      const stream = {
        source: 'connection' as const,
        adopted: true,
        connection_id: 12,
        guild_id: '42',
        events: [{ event_id: '5', occasion_id: '10', effective_at: null }],
        transport: 'held' as const,
      };
      vi.mocked(getConnection).mockResolvedValue(row);
      vi.mocked(getPromotionStream).mockResolvedValue(stream);
      const { client, onDirtyChange } = setup();
      await screen.findByTestId('api-connection-name');
      openTab('promotion');
      fireEvent.change(
        await screen.findByTestId('api-connection-binding-occasion-0'),
        {
          target: { value: '99' },
        },
      );
      const key = connectionKeys.promotionStream(ORG, 9);
      const query = client.getQueryCache().find({ queryKey: key })!;
      act(() => {
        if (branch === 'readOnly') {
          client.setQueryData(connectionKeys.detail(ORG, 9, 12), {
            ...row,
            archived_at: '2026-12-01T00:00:00Z',
          });
        } else {
          query.setState({
            data: undefined,
            status: branch === 'loading' ? 'pending' : 'error',
            fetchStatus: branch === 'loading' ? 'fetching' : 'idle',
            error: branch === 'error' ? new Error('stream unavailable') : null,
          });
        }
      });
      await waitFor(() =>
        expect(screen.queryByTestId('api-connection-binding-save')).toBeNull(),
      );
      expect(onDirtyChange).toHaveBeenLastCalledWith(true);
      expect(setPromotionBinding).not.toHaveBeenCalled();
      act(() => {
        client.setQueryData(key, {
          ...stream,
          events: [{ event_id: '5', occasion_id: '20', effective_at: null }],
        });
        if (branch === 'readOnly')
          client.setQueryData(connectionKeys.detail(ORG, 9, 12), row);
      });
      expect(
        await screen.findByTestId('api-connection-binding-occasion-0'),
      ).toHaveValue('99');
      expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    },
  );

  it('secret and binding draft survive navigation and breakpoint swaps', async () => {
    let mobile = false;
    const listeners = new Set<() => void>();
    vi.stubGlobal('matchMedia', (query: string) => ({
      get matches() {
        return mobile && query === '(max-width: 767px)';
      },
      media: query,
      addEventListener: (_: string, notify: () => void) =>
        listeners.add(notify),
      removeEventListener: (_: string, notify: () => void) =>
        listeners.delete(notify),
    }));
    vi.mocked(getConnection).mockResolvedValue(keyed);
    issuing(keyed);
    const { onDirtyChange } = setup();
    await screen.findByTestId('api-connection-name');
    const body = screen.getByTestId('api-connection-body');
    openTab('promotion');
    fireEvent.click(await screen.findByTestId('api-connection-binding-add'));
    const field = screen.getByTestId('api-connection-binding-event-0');
    fireEvent.change(field, { target: { value: '5' } });
    openTab('general');
    openTab('promotion');
    expect(screen.getByTestId('api-connection-binding-event-0')).toBe(field);
    openTab('inbound');
    fireEvent.click(screen.getByTestId('api-connection-key-rotate'));
    fireEvent.click(screen.getByTestId('api-connection-rotate-confirm'));
    const secret = await screen.findByTestId('api-connection-key-secret');
    expect(secret).toHaveTextContent(RAW_KEY);
    for (const next of [true, false]) {
      act(() => {
        mobile = next;
        listeners.forEach((notify) => notify());
      });
      expect(screen.getByTestId('api-connection-body')).toBe(body);
      expect(screen.getByTestId('api-connection-key-secret')).toBe(secret);
      expect(secret).toHaveTextContent(RAW_KEY);
      expect(screen.getByTestId('api-connection-binding-event-0')).toBe(field);
      expect(field).toHaveValue('5');
    }
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    openTab('promotion');
    expect(field).toBeVisible();
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    expect(screen.getByTestId('api-connection-save')).toBeDisabled();
  });

  it('leaving runs or recovery unmounts their query consumers', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    const { client } = setup();
    await screen.findByTestId('api-connection-name');
    for (const [section, testId, key] of [
      ['runs', 'api-connection-runs-tab', connectionKeys.runs(ORG, 9, 12)],
      [
        'recovery',
        'api-connection-recovery',
        connectionKeys.deliveries(ORG, 9, 12, null),
      ],
    ] as const) {
      openTab(section);
      expect(await screen.findByTestId(testId)).toBeVisible();
      const query = client.getQueryCache().find({ queryKey: key })!;
      expect(query.getObserversCount()).toBeGreaterThan(0);
      openTab('general');
      expect(screen.queryByTestId(testId)).toBeNull();
      expect(query.getObserversCount()).toBe(0);
    }
  });

  it('test_cas_reload_and_dirty_refetch_preserve_draft', async () => {
    const v1 = apiConnection();
    vi.mocked(getConnection).mockResolvedValue(v1);
    const { client, onDirtyChange } = setup();
    const name = await screen.findByTestId('api-connection-name');

    act(() => {
      client.setQueryData(
        connectionKeys.detail(ORG, 9, 12),
        apiConnection({ config_version: 2, name: 'Server rename' }),
      );
    });
    await waitFor(() => expect(name).toHaveValue('Server rename'));
    expect(screen.queryByTestId('api-connection-conflict')).toBeNull();

    fireEvent.change(name, { target: { value: 'My draft' } });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    act(() => {
      client.setQueryData(
        connectionKeys.detail(ORG, 9, 12),
        apiConnection({ config_version: 3, name: 'Second rename' }),
      );
    });
    expect(await screen.findByTestId('api-connection-conflict')).toBeVisible();
    expect(name).toHaveValue('My draft');

    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ config_version: 3, name: 'Second rename' }),
    );
    vi.mocked(updateConnection).mockRejectedValue({
      response: {
        status: 409,
        data: {
          code: 'configuration_changed',
          detail: 'configuration_changed',
        },
      },
    });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(updateConnection).toHaveBeenCalledWith(ORG, 12, {
        config_version: 2,
        name: 'My draft',
      }),
    );
    expect(name).toHaveValue('My draft');
    fireEvent.click(screen.getByTestId('api-connection-reload'));
    await waitFor(() => expect(name).toHaveValue('Second rename'));
    expect(screen.queryByTestId('api-connection-conflict')).toBeNull();
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false));
  });

  it('test_cas_reapply_rebases_draft_onto_latest', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    const { client } = setup();
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'My draft' } });
    const server = apiConnection({
      config_version: 2,
      name: 'Server rename',
      enabled: true,
    });
    act(() => {
      client.setQueryData(connectionKeys.detail(ORG, 9, 12), server);
    });
    await screen.findByTestId('api-connection-conflict');
    fireEvent.click(screen.getByTestId('api-connection-reapply'));
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-conflict')).toBeNull(),
    );
    expect(name).toHaveValue('My draft');
    expect(screen.getByTestId('api-connection-enabled')).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(updateConnection).not.toHaveBeenCalled();
    vi.mocked(updateConnection).mockResolvedValue(
      apiConnection({ config_version: 3, name: 'My draft', enabled: true }),
    );
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(updateConnection).toHaveBeenCalledWith(ORG, 12, {
        config_version: 2,
        name: 'My draft',
      }),
    );
  });

  it('test_saved_outbound_credential_leaves_no_cache_trace', async () => {
    const stored = apiConnection({
      outbound_base_url: 'https://ratings.example',
      outbound_auth: 'bearer',
      credential_present: true,
    });
    vi.mocked(getConnection).mockResolvedValue(stored);
    vi.mocked(updateConnection).mockResolvedValue(
      apiConnection({ ...stored, config_version: 2 }),
    );
    const { client, rerender } = setup();
    await screen.findByTestId('api-connection-name');
    fireEvent.click(screen.getByTestId('api-connection-credential-replace'));
    fireEvent.change(screen.getByTestId('api-connection-credential'), {
      target: { value: 'outbound-secret' },
    });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    await waitFor(() =>
      expect(updateConnection).toHaveBeenCalledWith(ORG, 12, {
        config_version: 1,
        outbound_credential: 'outbound-secret',
      }),
    );
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-save')).toBeDisabled(),
    );
    expect(cacheText(client)).not.toContain('outbound-secret');
    expect(browserStorageText()).not.toContain('outbound-secret');
    rerender({ open: false });
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-dialog')).toBeNull(),
    );
    expect(cacheText(client)).not.toContain('outbound-secret');
    expect(browserStorageText()).not.toContain('outbound-secret');
    expect(document.body.textContent).not.toContain('outbound-secret');
  });

  it('shows a mapped server error on the field and no success while pending', async () => {
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({
        outbound_base_url: 'https://ratings.example',
        outbound_auth: 'bearer',
      }),
    );
    vi.mocked(updateConnection).mockRejectedValue({
      response: {
        status: 400,
        data: { code: 'credential_required', detail: 'credential_required' },
      },
    });
    setup();
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Renamed' } });
    fireEvent.click(screen.getByTestId('api-connection-save'));
    expect(
      await screen.findByTestId('api-connection-credential-error'),
    ).toHaveTextContent(/credential/i);
  });

  it('closes and drops restricted queries when access is lost', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    const { client, rerender, onOpenChange } = setup();
    await screen.findByTestId('api-connection-name');
    expect(client.getQueryData(connectionKeys.detail(ORG, 9, 12))).toBeTruthy();
    rerender({
      access: makeOrgFeatureAccess({ ...fullAccess, canUseApiTokens: false }),
    });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(
      client.getQueryData(connectionKeys.detail(ORG, 9, 12)),
    ).toBeUndefined();
    expect(screen.queryByTestId('api-connection-dialog')).toBeNull();
  });

  it('access loss during key confirmation removes editor and secret', async () => {
    vi.mocked(getConnection).mockResolvedValue(keyed);
    let deliver: (() => void) | null = null;
    vi.mocked(issueConnectionKey).mockImplementation(
      (_org, _id, _opts, onSecret) =>
        new Promise((resolve) => {
          deliver = () => {
            onSecret({ id: 31, prefix: 'feedbeef', token: RAW_KEY });
            resolve(keyed);
          };
        }),
    );
    const { client, rerender, onOpenChange } = setup();
    await screen.findByTestId('api-connection-name');
    openTab('inbound');
    fireEvent.click(await screen.findByTestId('api-connection-key-rotate'));
    fireEvent.click(await screen.findByTestId('api-connection-rotate-confirm'));
    await waitFor(() => expect(issueConnectionKey).toHaveBeenCalledTimes(1));
    expect(screen.getByRole('alertdialog')).toBeInTheDocument();

    rerender({
      access: makeOrgFeatureAccess({ ...fullAccess, canUseApiTokens: false }),
    });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    await act(async () => {
      deliver?.();
    });

    expect(screen.queryByTestId('api-connection-dialog')).toBeNull();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(screen.queryByTestId('api-connection-key-secret')).toBeNull();
    expect(document.body.textContent).not.toContain(RAW_KEY);
    expect(document.body.style.pointerEvents).not.toBe('none');
    expect(cacheText(client)).not.toContain(RAW_KEY);
    expect(issueConnectionKey).toHaveBeenCalledTimes(1);
    expect(createConnection).not.toHaveBeenCalled();
    expect(updateConnection).not.toHaveBeenCalled();
    expect(revokeConnectionKey).not.toHaveBeenCalled();
  });

  it('initial detail failure cannot submit a partial connection', async () => {
    vi.mocked(getConnection).mockRejectedValue(
      Object.assign(new Error('Unavailable'), {
        response: { data: { detail: 'Unavailable' } },
      }),
    );
    const { rerender } = setup();
    expect(await screen.findByRole('alert')).toHaveTextContent(/unavailable/i);
    fireEvent.change(screen.getByTestId('api-connection-name'), {
      target: { value: 'Partial draft' },
    });
    const save = screen.getByTestId('api-connection-save');
    expect(save).toBeDisabled();
    fireEvent.click(save);
    fireEvent.keyDown(screen.getByTestId('api-connection-dialog'), {
      key: 'Enter',
    });
    expect(updateConnection).not.toHaveBeenCalled();
    expect(createConnection).not.toHaveBeenCalled();
    expect(issueConnectionKey).not.toHaveBeenCalled();

    rerender({ open: false });
    await waitFor(() =>
      expect(screen.queryByTestId('api-connection-dialog')).toBeNull(),
    );
    vi.mocked(getConnection).mockResolvedValue(
      apiConnection({ name: 'Ratings service' }),
    );
    rerender({ open: true });
    const name = await screen.findByTestId('api-connection-name');
    expect(name).toHaveValue('Ratings service');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByTestId('api-connection-save')).toBeDisabled();
    expect(updateConnection).not.toHaveBeenCalled();
    expect(createConnection).not.toHaveBeenCalled();
  });
});

interface HostOptions {
  manage?: boolean;
  add?: boolean;
  host?: boolean;
  openerRef?: { current: HTMLElement | null };
}

function setupWithHost(options: HostOptions) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const view = (open: boolean): ReactNode => (
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <div data-testid="org-settings-modal" tabIndex={-1}>
          {options.manage && (
            <button type="button" data-testid="api-connection-manage-12">
              Manage
            </button>
          )}
          {options.add && (
            <button type="button" data-testid="api-connection-create">
              Add connection
            </button>
          )}
          <ConnectionDialog
            orgId={ORG}
            access={fullAccess}
            connectionId={12}
            open={open}
            onOpenChange={vi.fn()}
            returnFocusRef={options.openerRef}
          />
        </div>
      </TooltipProvider>
    </QueryClientProvider>
  );
  const result = render(view(true));
  if (!options.host) {
    screen.getByTestId('org-settings-modal').removeAttribute('data-testid');
  }
  return { close: () => result.rerender(view(false)) };
}

function detachedButton(): HTMLElement {
  const el = document.createElement('button');
  document.body.appendChild(el);
  el.remove();
  return el;
}

describe('ConnectionDialog focus return', () => {
  it('close restores opener or replacement Manage then Add then host', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    const opener = document.createElement('button');
    opener.dataset.testid = 'external-opener';
    document.body.appendChild(opener);
    const first = setupWithHost({
      manage: true,
      add: true,
      host: true,
      openerRef: { current: opener },
    });
    await screen.findByTestId('api-connection-name');
    first.close();
    await waitFor(() => expect(opener).toHaveFocus());
    opener.remove();
    cleanup();

    const cases: [HostOptions, string][] = [
      [{ manage: true, add: true, host: true }, 'api-connection-manage-12'],
      [{ add: true, host: true }, 'api-connection-create'],
      [{ host: true }, 'org-settings-modal'],
    ];
    for (const [options, expected] of cases) {
      const view = setupWithHost({
        ...options,
        openerRef: { current: detachedButton() },
      });
      await screen.findByTestId('api-connection-name');
      view.close();
      await waitFor(() => expect(screen.getByTestId(expected)).toHaveFocus());
      expect(document.activeElement?.isConnected).toBe(true);
      cleanup();
    }
  });

  it('cancelled discard confirm restores the prior field and its value', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup();
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Draft' } });
    act(() => name.focus());
    fireEvent.keyDown(name, { key: 'Escape' });
    fireEvent.click(await screen.findByTestId('api-connection-discard-cancel'));
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-name')).toHaveFocus(),
    );
    expect(screen.getByTestId('api-connection-name')).toHaveValue('Draft');
  });

  it('cancelled discard falls back to the dialog when the prior field is gone', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup();
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Draft' } });
    const dialog = screen.getByTestId('api-connection-dialog');
    const transient = document.createElement('button');
    dialog.appendChild(transient);
    act(() => transient.focus());
    fireEvent.keyDown(transient, { key: 'Escape' });
    await screen.findByTestId('api-connection-discard-cancel');
    transient.remove();
    fireEvent.click(screen.getByTestId('api-connection-discard-cancel'));
    await waitFor(() => expect(dialog).toHaveFocus());
  });

  it('cancelled key confirm restores editor focus without discarding the draft', async () => {
    vi.mocked(getConnection).mockResolvedValue(apiConnection());
    setup();
    const name = await screen.findByTestId('api-connection-name');
    fireEvent.change(name, { target: { value: 'Draft' } });
    const archive = screen.getByTestId('api-connection-archive');
    act(() => archive.focus());
    fireEvent.click(archive);
    fireEvent.click(await screen.findByTestId('api-connection-archive-cancel'));
    await waitFor(() =>
      expect(screen.getByTestId('api-connection-archive')).toHaveFocus(),
    );
    expect(screen.getByTestId('api-connection-name')).toHaveValue('Draft');
    expect(screen.getByTestId('api-connection-cancel')).toHaveTextContent(
      'Cancel',
    );
  });
});
