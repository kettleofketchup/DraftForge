import { Badge } from '~/components/ui/badge';
import type { CapabilityConsentState } from './connectionSchemas';

const LABELS: Record<CapabilityConsentState['state'], string> = {
  granted: 'Consented',
  pending: 'Waiting for destination',
  none: 'Not consented',
  expired: 'Consent expired',
  revoked: 'Consent ended',
};

export function ConsentBadge({ consent }: { consent: CapabilityConsentState }) {
  const attested =
    consent.state === 'granted' && consent.source === 'operator_attested';
  return (
    <Badge
      variant={consent.state === 'granted' ? 'secondary' : 'outline'}
      data-testid="api-connection-consent-badge"
    >
      {attested ? 'Consented (operator attested)' : LABELS[consent.state]}
    </Badge>
  );
}
