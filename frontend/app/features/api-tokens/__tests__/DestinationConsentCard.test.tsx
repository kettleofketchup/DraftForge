// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import { DestinationConsentCard } from '../DestinationConsentCard';
import { requestDestinationConsent } from '../connectionApi';
import type {
  ApiConnection,
  CapabilityConsentState,
} from '../connectionSchemas';
import { apiConnection, connectionCredential } from './connectionFixtures';

vi.mock('../connectionApi', () => ({ requestDestinationConsent: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
afterEach(cleanup);
beforeEach(() => vi.clearAllMocks());
const access = makeOrgFeatureAccess({
  viewerPk: 9,
  canUseApiTokens: true,
  mmrSyncEnabled: true,
  promotionEnabled: true,
});
function ready(): ApiConnection {
  const row = apiConnection({
    enabled: true,
    inbound_enabled: true,
    inbound_credentials: [connectionCredential()],
    outbound_base_url: 'https://ratings.example',
    config_version: 4,
  });
  row.destination_consent.origin = 'https://ratings.example';
  return row;
}
function show(row = ready(), overrides = {}) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { mutations: { retry: false } } })
      }
    >
      <DestinationConsentCard
        connection={row}
        orgId={7}
        access={access}
        {...overrides}
      />
    </QueryClientProvider>,
  );
}
describe('DestinationConsentCard', () => {
  it('requests chosen capabilities using the saved version even with all directions off', async () => {
    const row = ready();
    vi.mocked(requestDestinationConsent).mockResolvedValue(row);
    show(row);
    expect(screen.getByText('https://ratings.example')).toBeInTheDocument();
    expect(
      screen.getByText(row.destination_consent.connection_ref),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/one challenge containing no player or promotion data/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/out-of-band configured DraftForge/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Request MMR push consent'));
    fireEvent.click(screen.getByRole('button', { name: 'Request consent' }));
    await waitFor(() =>
      expect(requestDestinationConsent).toHaveBeenCalledWith(7, 12, {
        config_version: 4,
        capabilities: ['mmr_push'],
      }),
    );
    expect(document.querySelector('form')).toBeNull();
  });
  it('shows pending times, cooldown and fixed delivery copy without rendering extra secrets', () => {
    const row = ready();
    row.destination_consent.capabilities.mmr_push.state = 'pending';
    row.destination_consent.challenge = {
      state: 'delivered',
      capabilities: ['mmr_push'],
      sent_at: '2099-11-20T10:00:00Z',
      expires_at: '2099-11-20T10:15:00Z',
      next_allowed_at: '2099-11-20T10:10:00Z',
      delivery_reason: 'secret-response-body',
    };
    Object.assign(row.destination_consent, {
      nonce: 'secret-nonce',
      nonce_hash: 'secret-hash',
      token: 'secret-token',
    });
    show(row);
    expect(screen.getByText('Waiting for destination')).toBeInTheDocument();
    expect(screen.getByText(/Available again/)).toBeInTheDocument();
    expect(document.querySelectorAll('time')).toHaveLength(3);
    expect(
      screen.getByRole('button', { name: 'Request consent' }),
    ).toBeDisabled();
    for (const secret of [
      'secret-response-body',
      'secret-nonce',
      'secret-hash',
      'secret-token',
    ])
      expect(document.body.textContent).not.toContain(secret);
  });
  it.each([
    ['granted', 'destination', null, 'Consented'],
    ['granted', 'operator_attested', null, 'Consented (operator attested)'],
    [
      'expired',
      'destination',
      'expired',
      'The consent expired. Request a new challenge to renew it.',
    ],
    [
      'revoked',
      'destination',
      'withdrawn',
      'The destination withdrew its consent.',
    ],
    [
      'revoked',
      'destination',
      'origin_changed',
      'The destination address changed, so its consent ended.',
    ],
  ] as const)('shows %s %s %s', (state, source, reason, copy) => {
    const row = ready();
    Object.assign(row.destination_consent.capabilities.mmr_push, {
      state,
      source,
      reason,
      expires_at: '2099-12-20T10:00:00Z',
    } satisfies Partial<CapabilityConsentState>);
    show(row);
    expect(screen.getByText(copy)).toBeInTheDocument();
    if (state === 'granted')
      expect(
        screen.getByText(
          source === 'destination'
            ? /Renews automatically/
            : /operator must renew/,
        ),
      ).toBeInTheDocument();
  });
  it('shows upgrade pause and the missing dedicated inbound key instruction', () => {
    const row = ready();
    row.inbound_credentials = [];
    row.last_error_code = 'destination_consent_required';
    row.mmr_push_enabled = true;
    show(row);
    expect(
      screen.getByText(/Outbound sync is paused until/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Issue an inbound key on the Inbound key tab first/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Request consent' }),
    ).toBeDisabled();
  });
  it('only offers unlocked capabilities and blocks requests for unsaved or read-only configurations', () => {
    const row = ready();
    show(row, { access: { ...access, mmrSyncEnabled: false }, dirty: true });
    expect(
      screen.queryByLabelText('Request MMR push consent'),
    ).not.toBeInTheDocument();
    expect(
      screen.getByLabelText('Request promotion push consent'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Request consent' }),
    ).toBeDisabled();
    expect(screen.getByText(/Save or discard/)).toBeInTheDocument();
  });
  it('shows only fixed accessible refusal text', async () => {
    vi.mocked(requestDestinationConsent).mockRejectedValue({
      response: {
        data: { code: 'consent_origin_blocked', detail: 'secret-error' },
      },
    });
    show();
    fireEvent.click(screen.getByLabelText('Request MMR pull consent'));
    fireEvent.click(screen.getByRole('button', { name: 'Request consent' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This destination is blocked by an operator.',
    );
    expect(document.body.textContent).not.toContain('secret-error');
  });
});
