// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Form } from '~/components/ui/form';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import { ConnectionMmrPullTab } from '../ConnectionMmrPullTab';
import { ConnectionMmrPushTab } from '../ConnectionMmrPushTab';
import { ConnectionPromotionTab } from '../ConnectionPromotionTab';
import { ConnectionRecoveryPanel } from '../ConnectionRecoveryPanel';
import {
  connectionDirections,
  connectionStatus,
} from '../apiConnectionColumns';
import { runKindLabel } from '../connectionRunColumns';
import {
  connectionFormValues,
  type ApiConnection,
  type ConnectionForm,
} from '../connectionSchemas';
import { apiConnection } from './connectionFixtures';

vi.mock('../connectionQueries', () => ({
  useTestConnection: () => ({ isPending: false }),
  usePullNow: () => ({ isPending: false }),
  usePromotionStream: () => ({}),
  useSetPromotionBinding: () => ({}),
  useConnectionDeliveries: () => ({
    data: {
      counts: { pending: 0, retry: 0, in_flight: 0, paused: 2 },
      reasons: { paused: { destination_consent_required: 2 } },
    },
  }),
  usePromotionOutbox: () => ({
    data: {
      counts: {
        pending: 0,
        retry: 0,
        paused: 2,
        backlog_held: 1,
        reconciliation_required: 0,
        applied: 0,
      },
      reasons: { paused: { destination_consent_required: 2 } },
    },
  }),
  useResumeDeliveries: () => ({}),
  useResyncDeliveries: () => ({}),
  useResumePromotion: () => ({}),
  useSendPromotionBacklog: () => ({}),
}));
afterEach(cleanup);
beforeEach(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
});
const access = makeOrgFeatureAccess({
  viewerPk: 9,
  mmrSyncEnabled: true,
  canUseMmrSync: true,
  promotionEnabled: true,
  canUseApiTokens: true,
});
const directions = [
  ['mmr_pull', 'mmr_pull_enabled', 'pull', ConnectionMmrPullTab],
  ['mmr_push', 'mmr_push_enabled', 'push', ConnectionMmrPushTab],
  [
    'promotion_push',
    'promotion_push_enabled',
    'promotion',
    ConnectionPromotionTab,
  ],
] as const;
function Harness({
  row,
  Tab,
}: {
  row: ApiConnection;
  Tab: typeof ConnectionMmrPushTab;
}) {
  const form = useForm<ConnectionForm>({
    defaultValues: connectionFormValues(row),
  });
  return (
    <Form {...form}>
      <Tab
        form={form}
        saved={row}
        dirty={false}
        readOnly={false}
        orgId={7}
        access={access}
      />
      <output data-testid="intent">{JSON.stringify(form.watch())}</output>
    </Form>
  );
}
function wrap(node: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      {node}
    </QueryClientProvider>,
  );
}
describe('consent-aware controls', () => {
  for (const [capability, flag, tab, Tab] of directions) {
    it(`${tab} cannot enable or test without consent`, () => {
      const row = apiConnection({
        enabled: true,
        promotion_stream: true,
        outbound_base_url: 'https://ratings.example',
      });
      wrap(<Harness row={row} Tab={Tab} />);
      expect(
        screen.getByTestId(`api-connection-${flag.replaceAll('_', '-')}`),
      ).toBeDisabled();
      expect(screen.getByTestId(`api-connection-${tab}-test`)).toBeDisabled();
      if (tab === 'pull')
        expect(screen.getByTestId('api-connection-pull-now')).toBeDisabled();
      expect(screen.getByText('Not consented')).toBeInTheDocument();
      expect(
        screen.getByTestId(`api-connection-${flag.replaceAll('_', '-')}`),
      ).toHaveAccessibleDescription(/The destination must consent/);
    });
    it.each(['expired', 'withdrawn', 'none'] as const)(
      `${tab} lets a paused %s direction turn off`,
      (reason) => {
        const row = apiConnection({
          enabled: true,
          promotion_stream: true,
          outbound_base_url: 'https://ratings.example',
          [flag]: true,
        });
        Object.assign(row.destination_consent.capabilities[capability], {
          state:
            reason === 'none'
              ? 'none'
              : reason === 'expired'
                ? 'expired'
                : 'revoked',
          reason: reason === 'none' ? null : reason,
        });
        wrap(<Harness row={row} Tab={Tab} />);
        const toggle = screen.getByTestId(
          `api-connection-${flag.replaceAll('_', '-')}`,
        );
        expect(toggle).toBeEnabled();
        fireEvent.click(toggle);
        expect(
          JSON.parse(screen.getByTestId('intent').textContent ?? '{}')[flag],
        ).toBe(false);
        expect(toggle).toBeDisabled();
        expect(screen.getByTestId(`api-connection-${tab}-test`)).toBeDisabled();
        if (tab === 'pull')
          expect(screen.getByTestId('api-connection-pull-now')).toBeDisabled();
      },
    );
  }
  it('blocks recovery sends and explains automatic consent resumption', () => {
    wrap(
      <ConnectionRecoveryPanel
        orgId={7}
        access={access}
        connection={apiConnection({ promotion_stream: true })}
        readOnly={false}
      />,
    );
    for (const id of [
      'deliveries-resume',
      'deliveries-resync',
      'promotion-resume',
      'promotion-send-backlog',
    ])
      expect(screen.getByTestId(`api-connection-${id}`)).toBeDisabled();
    expect(
      screen.getAllByText(
        'Resumes automatically when the destination consents.',
      ),
    ).toHaveLength(2);
  });
  it('marks enabled directions and row status paused and labels a challenge run', () => {
    const row = apiConnection({ enabled: true, mmr_push_enabled: true });
    expect(connectionStatus(row).label).toBe(
      'Paused: awaiting destination consent',
    );
    expect(connectionDirections(row)).toEqual(['MMR push (awaiting consent)']);
    expect(runKindLabel({ kind: 'consent_challenge' })).toBe(
      'Destination consent challenge',
    );
  });
});
