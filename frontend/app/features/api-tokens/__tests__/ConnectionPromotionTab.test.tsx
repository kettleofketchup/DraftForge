// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { useEffect, useState } from 'react';
import { useForm, type UseFormReturn } from 'react-hook-form';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Form } from '~/components/ui/form';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { OrgFeatureAccess } from '~/features/org-features';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import {
  ConnectionPromotionTab,
  isBindingDraftDirty,
  type BindingDraft,
} from '../ConnectionPromotionTab';
import { getPromotionStream, setPromotionBinding } from '../connectionApi';
import { connectionKeys } from '../connectionQueryKeys';
import {
  connectionFormValues,
  type ApiConnection,
  type ConnectionForm,
  type PromotionStream,
} from '../connectionSchemas';
import { apiConnection, promotionStream } from './connectionFixtures';

vi.mock('../connectionApi', async (original) => ({
  ...(await original<typeof import('../connectionApi')>()),
  getPromotionStream: vi.fn(),
  setPromotionBinding: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const access = makeOrgFeatureAccess({
  viewerPk: 9,
  promotionEnabled: true,
  canUseApiTokens: true,
});
const ORG = 7;
const key = connectionKeys.promotionStream(ORG, 9);
const clients: QueryClient[] = [];

function setup(
  options: {
    stream?: PromotionStream;
    readOnly?: boolean;
    access?: OrgFeatureAccess;
    saved?: ApiConnection;
    loading?: boolean;
  } = {},
) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
      mutations: { retry: false },
    },
  });
  clients.push(client);
  if (!options.loading)
    client.setQueryData(key, options.stream ?? promotionStream());
  const onOuterSubmit = vi.fn((e: React.FormEvent) => e.preventDefault());
  const onDirty = vi.fn();
  function Harness({
    saved = options.saved ?? apiConnection(),
  }: {
    saved?: ApiConnection;
  }) {
    const form = useForm<ConnectionForm>({
      defaultValues: connectionFormValues(saved),
    });
    const [draft, setDraft] = useState<BindingDraft | null>(null);
    useEffect(() => {
      onDirty(isBindingDraftDirty(draft));
    }, [draft, onDirty]);
    return (
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <Form {...form}>
            <form onSubmit={onOuterSubmit} data-testid="outer-form">
              <ConnectionPromotionTab
                form={form}
                saved={saved}
                dirty={false}
                readOnly={options.readOnly ?? false}
                orgId={ORG}
                access={options.access ?? access}
                bindingDraft={draft}
                onBindingDraftChange={setDraft}
              />
            </form>
          </Form>
        </TooltipProvider>
      </QueryClientProvider>
    );
  }
  const view = render(<Harness />);
  return { ...view, client, onOuterSubmit, onDirty, Harness };
}

const organization = () =>
  screen.getByRole('radio', { name: 'Organization contacts' });
const event = () => screen.getByRole('radio', { name: 'Event invitations' });
const save = () =>
  screen.getByRole('button', { name: 'Save promotion binding' });

beforeEach(() => {
  vi.mocked(getPromotionStream).mockReset();
  vi.mocked(setPromotionBinding).mockReset();
});
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.clear());
});

describe('contribution credit settings', () => {
  it('retains unsaved mode after a background refresh fails and can retry it', async () => {
    vi.mocked(getPromotionStream).mockRejectedValueOnce(new Error('offline'));
    vi.mocked(getPromotionStream).mockResolvedValueOnce(promotionStream());
    const { client } = setup();
    fireEvent.click(organization());
    await act(async () => {
      await client.refetchQueries({ queryKey: key });
    });
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
    expect(organization().getAttribute('aria-checked')).toBe('true');
    fireEvent.click(
      screen.getByRole('button', { name: 'Retry promotion stream' }),
    );
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(organization().getAttribute('aria-checked')).toBe('true');
  });
  it('saves organization contacts with no mappings while push stays off, without submitting the outer form', async () => {
    vi.mocked(setPromotionBinding).mockResolvedValue(
      promotionStream({
        credit_mode: 'organization',
        credit_policy_revision: 2,
      }),
    );
    const { onOuterSubmit, onDirty } = setup();
    expect(event().getAttribute('aria-checked')).toBe('true');
    fireEvent.click(organization());
    expect(
      screen.getByText('DM delivery outcomes do not earn points.'),
    ).toBeTruthy();
    expect(screen.getByText(/No event mappings required/)).toBeTruthy();
    expect(onDirty).toHaveBeenLastCalledWith(true);
    fireEvent.click(save());
    await waitFor(() =>
      expect(setPromotionBinding).toHaveBeenCalledWith(
        ORG,
        12,
        [],
        'organization',
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toContain(
        'Promotion binding saved',
      ),
    );
    expect(onOuterSubmit).not.toHaveBeenCalled();
    expect(screen.getByTestId('outer-form').querySelector('form')).toBeNull();
    expect(
      screen
        .getByRole('switch', { name: 'Promotion push' })
        .getAttribute('aria-checked'),
    ).toBe('false');
    expect(screen.queryByText(/reconciliation succeeded/i)).toBeNull();
  });

  it('retains dirty mode and rows on transport-only refetch, and flags a policy revision change before reloading', async () => {
    const { client, onDirty } = setup();
    fireEvent.click(organization());
    fireEvent.click(screen.getByRole('button', { name: 'Add event' }));
    fireEvent.change(screen.getByLabelText('Event ID'), {
      target: { value: '5' },
    });
    fireEvent.change(screen.getByLabelText('Occasion ID'), {
      target: { value: '6' },
    });
    await act(async () => {
      client.setQueryData(key, promotionStream({ transport: 'connection' }));
    });
    expect(organization().getAttribute('aria-checked')).toBe('true');
    expect((screen.getByLabelText('Event ID') as HTMLInputElement).value).toBe(
      '5',
    );
    expect(screen.queryByTestId('api-connection-binding-conflict')).toBeNull();
    await act(async () => {
      client.setQueryData(key, promotionStream({ credit_policy_revision: 2 }));
    });
    expect(screen.getByTestId('api-connection-binding-conflict')).toBeTruthy();
    expect(organization().getAttribute('aria-checked')).toBe('true');
    expect(save().hasAttribute('disabled')).toBe(true);
    fireEvent.click(
      screen.getByRole('button', { name: 'Load latest bindings' }),
    );
    await waitFor(() =>
      expect(event().getAttribute('aria-checked')).toBe('true'),
    );
    expect(screen.queryByLabelText('Event ID')).toBeNull();
    expect(onDirty).toHaveBeenLastCalledWith(false);
  });

  it('keeps an unsaved choice when only the connection settings are saved', () => {
    const { rerender, Harness } = setup();
    fireEvent.click(organization());
    rerender(<Harness saved={apiConnection({ config_version: 2 })} />);
    expect(organization().getAttribute('aria-checked')).toBe('true');
  });

  it('locks historical policy without disabling unrelated event mapping saves', async () => {
    vi.mocked(setPromotionBinding).mockResolvedValue(
      promotionStream({ credit_mode_locked: true }),
    );
    setup({ stream: promotionStream({ credit_mode_locked: true }) });
    expect(organization().hasAttribute('disabled')).toBe(true);
    expect(
      screen.getByText(/operator must preview and reconcile/i),
    ).toBeTruthy();
    fireEvent.click(save());
    await waitFor(() =>
      expect(setPromotionBinding).toHaveBeenCalledWith(ORG, 12, [], undefined),
    );
  });

  it.each([
    { readOnly: true },
    {
      stream: promotionStream({
        source: 'deployment',
        adopted: false,
        credit_mode: 'organization',
      }),
    },
    { access: makeOrgFeatureAccess({ ...access, canUseApiTokens: false }) },
  ])(
    'does not expose editing for restricted/deployment configuration %j',
    (options) => {
      setup(options);
      expect(screen.queryByRole('radio')).toBeNull();
      expect(
        screen.queryByRole('button', { name: 'Save promotion binding' }),
      ).toBeNull();
    },
  );

  it('shows contribution mode in read-only deployment configuration', () => {
    setup({
      stream: promotionStream({
        source: 'deployment',
        adopted: false,
        credit_mode: 'organization',
      }),
    });
    expect(
      screen.getByText(/Contribution credit: Organization contacts/),
    ).toBeTruthy();
  });

  it('has an accessible loading state and retries a failed stream query', async () => {
    let reject!: (reason: unknown) => void;
    vi.mocked(getPromotionStream).mockReturnValueOnce(
      new Promise((_, no) => {
        reject = no;
      }),
    );
    vi.mocked(getPromotionStream).mockResolvedValueOnce(promotionStream());
    setup({ loading: true });
    expect(screen.getByRole('status').textContent).toContain(
      'Loading promotion stream',
    );
    await act(async () => reject(new Error('offline')));
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
    fireEvent.click(
      screen.getByRole('button', { name: 'Retry promotion stream' }),
    );
    await waitFor(() => expect(event()).toBeTruthy());
  });

  it('validates mapping rows and stops Enter from submitting the outer settings form', () => {
    const { onOuterSubmit } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Add event' }));
    expect(save().hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('alert').textContent).toContain(
      'positive whole numbers',
    );
    expect(
      fireEvent.keyDown(screen.getByLabelText('Event ID'), {
        key: 'Enter',
        code: 'Enter',
      }),
    ).toBe(false);
    expect(onOuterSubmit).not.toHaveBeenCalled();
    expect(setPromotionBinding).not.toHaveBeenCalled();
  });

  it('disables edits while saving and announces persisted success', async () => {
    let resolve!: (value: PromotionStream) => void;
    vi.mocked(setPromotionBinding).mockReturnValueOnce(
      new Promise((yes) => {
        resolve = yes;
      }),
    );
    setup();
    fireEvent.click(organization());
    fireEvent.click(save());
    await waitFor(() =>
      expect(
        screen
          .getByRole('button', { name: 'Saving promotion binding…' })
          .hasAttribute('disabled'),
      ).toBe(true),
    );
    expect(organization().hasAttribute('disabled')).toBe(true);
    expect(
      screen
        .getByRole('button', { name: 'Add event' })
        .hasAttribute('disabled'),
    ).toBe(true);
    await act(async () =>
      resolve(
        promotionStream({
          credit_mode: 'organization',
          credit_policy_revision: 2,
        }),
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toContain(
        'Promotion binding saved',
      ),
    );
  });

  it.each(['credit_mode_locked', 'credit_mode_mismatch', 'stale_policy'])(
    'explains %s without claiming a successful save',
    async (code) => {
      vi.mocked(setPromotionBinding).mockRejectedValue({
        response: { status: 409, data: { code } },
      });
      setup();
      fireEvent.click(organization());
      fireEvent.click(save());
      await waitFor(() =>
        expect(screen.getByRole('alert').textContent).toMatch(
          /operator|reload/i,
        ),
      );
      expect(screen.queryByRole('status')).toBeNull();
      expect(organization().getAttribute('aria-checked')).toBe('true');
    },
  );
});

it('clears stale success when the saved connection version changes', async () => {
  vi.mocked(setPromotionBinding).mockResolvedValue(promotionStream());
  const { rerender, Harness } = setup();
  fireEvent.click(save());
  await waitFor(() => expect(screen.getByRole('status')).toBeTruthy());
  rerender(<Harness saved={apiConnection({ config_version: 2 })} />);
  expect(screen.queryByRole('status')).toBeNull();
});

const grantsAccess = makeOrgFeatureAccess({
  viewerPk: 9,
  promotionEnabled: true,
  mmrSyncEnabled: true,
  canUseApiTokens: true,
});

describe('ConnectionPromotionTab', () => {
  it('saved inbound grants note tracks unsaved operation changes', async () => {
    vi.mocked(getPromotionStream).mockResolvedValue(
      promotionStream({
        source: 'none',
        adopted: false,
        connection_id: null,
        guild_id: '42',
        transport: 'none',
      }),
    );
    const row = apiConnection({
      operations: ['promotion:read', 'promotion:write'],
    });
    let form!: UseFormReturn<ConnectionForm>;
    function Harness({ saved }: { saved: ApiConnection | null }) {
      form = useForm<ConnectionForm>({
        defaultValues: connectionFormValues(row),
      });
      return (
        <Form {...form}>
          <ConnectionPromotionTab
            form={form}
            saved={saved}
            dirty={form.formState.isDirty}
            readOnly={false}
            orgId={7}
            access={grantsAccess}
            bindingDraft={null}
            onBindingDraftChange={vi.fn()}
          />
        </Form>
      );
    }
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const view = (saved: ApiConnection | null) => (
      <QueryClientProvider client={client}>
        <Harness saved={saved} />
      </QueryClientProvider>
    );
    const { rerender } = render(view(row));
    expect(
      screen.getByRole('heading', { name: 'Saved inbound grants' }),
    ).toBeVisible();
    expect(screen.queryByText('Save to update this summary.')).toBeNull();
    act(() =>
      form.setValue('operations', ['promotion:write', 'promotion:read']),
    );
    expect(screen.queryByText('Save to update this summary.')).toBeNull();
    act(() =>
      form.setValue('operations', ['promotion:read'], { shouldDirty: true }),
    );
    expect(screen.getByText('Save to update this summary.')).toBeVisible();
    // The summary still describes the saved grants, not the unsaved selection.
    expect(
      screen.getByTestId('api-connection-promotion-grant-list'),
    ).toHaveTextContent('Write contact receipts and promotion points: granted');
    const saved = {
      ...row,
      operations: ['promotion:read'] as ApiConnection['operations'],
    };
    act(() => form.reset(connectionFormValues(saved)));
    rerender(view(saved));
    expect(screen.queryByText('Save to update this summary.')).toBeNull();
    act(() => form.setValue('operations', []));
    expect(screen.getByText('Save to update this summary.')).toBeVisible();
    rerender(view(null));
    expect(screen.queryByText('Save to update this summary.')).toBeNull();
  });
});
