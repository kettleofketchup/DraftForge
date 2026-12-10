import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';

const PENDING = new Set([
  'awaiting_state',
  'connecting',
  'connection_lost',
  'kicked',
  'draft_identity_mismatch',
]);

interface UnsupportedDraftProps {
  embedded: boolean;
  connected: boolean;
  reason: string;
  recoveryRequested: boolean;
  onReconnect: () => void;
  onClose: () => void;
}

export function UnsupportedDraft({
  embedded,
  connected,
  reason,
  recoveryRequested,
  onReconnect,
  onClose,
}: UnsupportedDraftProps) {
  if (PENDING.has(reason))
    return (
      <div
        className="flex h-full items-center justify-center p-6"
        data-testid="herodraft-loading"
      >
        <p role="status" aria-live="polite" className="text-muted-foreground">
          Loading draft...
        </p>
      </div>
    );
  const unreadable = [
    'invalid_configuration',
    'invalid_full_state',
    'invalid_configuration_revision',
  ].includes(reason);
  return (
    <section
      className="flex h-full flex-col items-center justify-center gap-4 p-6 text-center"
      data-testid="herodraft-unsupported"
    >
      <div role="status" aria-live="polite" className="space-y-2">
        <h2 className="text-xl font-semibold">
          {embedded
            ? 'Hero draft unavailable in this client'
            : 'This draft cannot be displayed in this client.'}
        </h2>
        <p>
          {unreadable
            ? 'Draft configuration could not be read. Reconnect to request the latest state.'
            : 'Its game or catalog configuration is not supported here.'}
        </p>
        <p>No picks or chat messages can be sent from this view.</p>
        <p className="text-muted-foreground">
          Connection:{' '}
          {connected
            ? 'Live — waiting for a supported update'
            : 'Waiting for connection'}
        </p>
      </div>
      <div className="flex flex-wrap justify-center gap-2">
        <PrimaryButton
          autoFocus={recoveryRequested}
          onClick={onReconnect}
          data-testid="herodraft-unsupported-reconnect"
        >
          Reconnect
        </PrimaryButton>
        {!embedded && (
          <SecondaryButton onClick={onClose}>Return to bracket</SecondaryButton>
        )}
      </div>
    </section>
  );
}
