// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, render, screen } from '@testing-library/react';
import { useForm, type UseFormReturn } from 'react-hook-form';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Form } from '~/components/ui/form';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import { ConnectionPromotionTab } from '../ConnectionPromotionTab';
import { getPromotionStream } from '../connectionApi';
import {
  connectionFormValues,
  type ApiConnection,
  type ConnectionForm,
} from '../connectionSchemas';
import { apiConnection } from './connectionFixtures';

vi.mock('../connectionApi', () => ({ getPromotionStream: vi.fn() }));

const access = makeOrgFeatureAccess({
  viewerPk: 9,
  promotionEnabled: true,
  mmrSyncEnabled: true,
  canUseApiTokens: true,
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ConnectionPromotionTab', () => {
  it('saved inbound grants note tracks unsaved operation changes', async () => {
    vi.mocked(getPromotionStream).mockResolvedValue({
      source: 'none',
      adopted: false,
      connection_id: null,
      guild_id: '42',
      events: [],
      transport: 'none',
    });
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
            access={access}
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
