import { useEffect, useState } from 'react';

import { DOCS_BASE } from '~/components/feature/FeatureCard';
import { PrimaryButton } from '~/components/ui/buttons';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import type { OrgFeatureAccess } from '~/features/org-features';
import { getLogger } from '~/lib/logger';
import { ConsentBadge } from './ConsentBadge';
import { useRequestDestinationConsent } from './connectionQueries';
import {
  consentChallengeMessage,
  consentReasonMessage,
  type ApiConnection,
} from './connectionSchemas';
import {
  CONSENT_CAPABILITIES,
  CONSENT_REQUIRED,
  consentRequestErrorCode,
  consentRequestErrorMessage,
  type Capability,
} from './destinationConsent';

const log = getLogger('api-tokens/consent');
const OPEN_STATES = ['queued', 'sending', 'delivered'];

export interface DestinationConsentCardProps {
  connection: ApiConnection;
  orgId?: number;
  access?: OrgFeatureAccess;
  readOnly?: boolean;
  dirty?: boolean;
}

export function DestinationConsentCard({
  connection,
  orgId,
  access,
  readOnly = false,
  dirty = false,
}: DestinationConsentCardProps) {
  const state = connection.destination_consent;
  const challenge = state.challenge;
  const request = useRequestDestinationConsent(orgId ?? 0, connection.id);
  const [selected, setSelected] = useState<Capability[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now);
  const expires = challenge?.expires_at ? Date.parse(challenge.expires_at) : 0;
  const next = challenge?.next_allowed_at
    ? Date.parse(challenge.next_allowed_at)
    : 0;
  const open = Boolean(
    challenge && OPEN_STATES.includes(challenge.state) && expires > now,
  );
  const cooling = next > now;
  useEffect(() => {
    const end = Math.max(expires, next);
    if (!(end > Date.now())) return;
    const timer = setInterval(() => {
      const time = Date.now();
      setNow(time);
      if (time >= end) clearInterval(timer);
    }, 1000);
    return () => clearInterval(timer);
  }, [expires, next]);

  const choices = CONSENT_CAPABILITIES.filter(({ capability }) =>
    capability === 'promotion_push'
      ? access?.promotionEnabled
      : access?.mmrSyncEnabled,
  );
  const capabilities = choices
    .map(({ capability }) => capability)
    .filter((capability) => selected.includes(capability));
  const keyMissing =
    connection.legacy_multi_credential ||
    !connection.inbound_credentials.some((key) => !key.revoked_at);
  const reason =
    readOnly || connection.archived_at || !access?.canUseApiTokens || !orgId
      ? 'This connection is read-only.'
      : dirty
        ? 'Save or discard your changes before requesting consent.'
        : !connection.enabled
          ? 'Enable this connection and save before requesting consent.'
          : !connection.inbound_enabled
            ? 'Enable inbound access and save before requesting consent.'
            : keyMissing
              ? 'Issue an inbound key on the Inbound key tab first: the destination uses it to confirm. A dedicated connection key is required.'
              : !state.origin
                ? 'Add a destination and save before requesting consent.'
                : null;
  const send = async (): Promise<void> => {
    if (
      reason ||
      open ||
      cooling ||
      capabilities.length === 0 ||
      request.isPending
    )
      return;
    setError(null);
    try {
      await request.mutateAsync({
        config_version: connection.config_version,
        capabilities,
      });
    } catch (err) {
      const known = consentRequestErrorCode(err);
      log.error('destination_consent_request_failed', {
        system: 'org',
        subsystem: 'api_connections',
        orgId,
        connectionId: connection.id,
        code: known ?? 'request_failed',
      });
      setError(consentRequestErrorMessage(err));
    }
  };

  return (
    <section
      className="flex min-w-0 flex-col gap-4 rounded-md border border-border p-4"
      aria-labelledby="api-connection-consent-heading"
      data-testid="api-connection-destination-consent"
    >
      <h3
        id="api-connection-consent-heading"
        className="text-base font-semibold"
      >
        Destination consent
      </h3>
      <dl className="flex flex-col gap-2 text-sm">
        <div>
          <dt className="text-muted-foreground">Destination origin</dt>
          <dd className="break-all">
            {state.origin ?? 'No saved destination'}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Connection reference</dt>
          <dd className="break-all font-mono text-xs">
            {state.connection_ref}
          </dd>
        </div>
      </dl>
      <ul className="flex flex-col gap-3" aria-label="Consent by capability">
        {CONSENT_CAPABILITIES.map(({ capability, label }) => {
          const consent = state.capabilities[capability];
          return (
            <li
              key={capability}
              className="flex flex-col gap-1 text-sm"
              data-testid={`api-connection-consent-${capability}`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{label}</span>
                <ConsentBadge consent={consent} />
              </div>
              {consent.state === 'granted' && consent.expires_at && (
                <p className="text-xs text-muted-foreground">
                  Until <ConsentTime value={consent.expires_at} />.{' '}
                  {consent.source === 'destination'
                    ? 'Renews automatically while this direction is on.'
                    : 'A site operator must renew this attestation.'}
                </p>
              )}
              {consent.reason && (
                <p className="text-xs text-muted-foreground">
                  {consentReasonMessage(consent.reason)}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-sm text-muted-foreground">
        {CONSENT_REQUIRED} Requesting consent sends one challenge containing no
        player or promotion data. Direction switches remain off until you enable
        them; enabled directions paused for consent resume automatically.
      </p>
      {challenge && (
        <div
          role="status"
          className="flex flex-col gap-1 text-xs text-muted-foreground"
          data-testid="api-connection-consent-challenge"
        >
          <p>
            {consentChallengeMessage(
              challenge.state,
              challenge.delivery_reason,
            )}
          </p>
          {challenge.sent_at && (
            <p>
              Sent <ConsentTime value={challenge.sent_at} />
            </p>
          )}
          {challenge.expires_at && (
            <p>
              Expires <ConsentTime value={challenge.expires_at} />
              {open
                ? ` (${Math.ceil((expires - now) / 60000)} minutes remaining)`
                : ''}
            </p>
          )}
          {challenge.next_allowed_at && (
            <p>
              Available again <ConsentTime value={challenge.next_allowed_at} />
            </p>
          )}
        </div>
      )}
      <fieldset
        className="flex flex-col gap-2"
        disabled={Boolean(reason) || request.isPending}
      >
        <legend className="mb-2 text-sm font-medium">
          Request capabilities
        </legend>
        {choices.map(({ capability, label }) => (
          <div key={capability} className="flex min-h-11 items-center gap-3">
            <Switch
              id={`api-connection-consent-select-${capability}`}
              aria-label={`Request ${capability === 'promotion_push' ? 'promotion push' : label} consent`}
              data-testid={`api-connection-consent-select-${capability}`}
              checked={selected.includes(capability)}
              onCheckedChange={(checked) =>
                setSelected((current) =>
                  checked
                    ? [...current, capability]
                    : current.filter((item) => item !== capability),
                )
              }
            />
            <Label htmlFor={`api-connection-consent-select-${capability}`}>
              {label}
            </Label>
          </div>
        ))}
        {!choices.length && (
          <p className="text-xs text-muted-foreground">
            Unlock MMR sync or promotion to request consent.
          </p>
        )}
      </fieldset>
      <div>
        <PrimaryButton
          type="button"
          size="sm"
          className="min-h-11 sm:min-h-8"
          disabled={
            Boolean(reason) ||
            open ||
            cooling ||
            capabilities.length === 0 ||
            request.isPending
          }
          onClick={() => void send()}
          aria-describedby="api-connection-consent-request-reason"
          data-testid="api-connection-consent-request"
        >
          {request.isPending ? 'Requesting consent…' : 'Request consent'}
        </PrimaryButton>
      </div>
      <p
        id="api-connection-consent-request-reason"
        className="text-xs text-muted-foreground"
      >
        {reason ??
          (open
            ? 'Waiting for the destination to answer before another request.'
            : cooling
              ? 'Wait for the consent challenge cooldown before requesting another.'
              : 'Choose the capabilities the destination should approve.')}
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex flex-col gap-2 border-t border-border pt-3 text-sm">
        <h4 className="font-medium">What the destination must do</h4>
        <ol className="flex list-inside list-decimal flex-col gap-2 text-muted-foreground">
          <li>
            Accept POST{' '}
            <code className="break-all text-xs">{state.challenge_path}</code> on
            its HTTPS origin.
          </li>
          <li>
            Within 15 minutes, send the hello with the received challenge and
            this connection&apos;s inbound key to POST{' '}
            <code className="break-all text-xs">{state.callback_path}</code> on
            its out-of-band configured DraftForge address. Treat challenge
            fields as untrusted; never send the key to a challenge-supplied
            address.
          </li>
        </ol>
        <a
          className="underline underline-offset-2"
          href={`${DOCS_BASE}/features/org-api-connections/#destination-consent`}
          target="_blank"
          rel="noreferrer"
        >
          Destination consent protocol
        </a>
      </div>
    </section>
  );
}

function ConsentTime({ value }: { value: string }) {
  return <time dateTime={value}>{new Date(value).toLocaleString()}</time>;
}
