import {
  connectionErrorCode,
  connectionErrorMessage,
  type ApiConnection,
  type ConsentState,
} from './connectionSchemas';

export type Capability = keyof ConsentState['capabilities'];

export const CONSENT_CAPABILITIES = [
  { capability: 'mmr_pull', flag: 'mmr_pull_enabled', label: 'MMR pull' },
  { capability: 'mmr_push', flag: 'mmr_push_enabled', label: 'MMR push' },
  {
    capability: 'promotion_push',
    flag: 'promotion_push_enabled',
    label: 'Promotion push',
  },
] as const;

export const CONSENT_REQUIRED =
  'Outbound sync is paused until the destination consents.';

export function canEnableDirection(
  connection: ApiConnection,
  capability: Capability,
): boolean {
  return (
    connection.destination_consent.capabilities[capability].state === 'granted'
  );
}

export function consentBlockedReason(
  connection: ApiConnection | null,
  capability: Capability,
): string | null {
  return connection && canEnableDirection(connection, capability)
    ? null
    : CONSENT_REQUIRED;
}

const CONSENT_REQUEST_CODES = new Set([
  'configuration_changed',
  'connection_disabled',
  'inbound_disabled',
  'consent_requires_connection_key',
  'consent_cooldown',
  'consent_daily_limit',
  'consent_origin_limited',
  'consent_origin_suppressed',
  'consent_origin_blocked',
  'consent_renewal_invalid',
  'feature_not_enabled',
  'invalid_url',
  'invalid_payload',
]);

export function consentRequestErrorCode(err: unknown): string | undefined {
  const code = connectionErrorCode(err);
  return code && CONSENT_REQUEST_CODES.has(code) ? code : undefined;
}

export function consentRequestErrorMessage(err: unknown): string {
  const code = consentRequestErrorCode(err);
  return code
    ? connectionErrorMessage(code)
    : 'Could not request destination consent. Reload and try again.';
}
