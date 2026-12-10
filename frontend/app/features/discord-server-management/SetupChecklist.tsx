import { CheckCircle2, XCircle } from 'lucide-react';
import { PrimaryButton } from '~/components/ui/buttons';
import { COPY, SETUP_LABELS, setupReasonText } from './copy';
import type { SetupChecklist as SetupChecklistType } from './schemas';

const ORDER: readonly (keyof SetupChecklistType)[] = [
  'verified_guild',
  'server_bits',
  'admin_role',
  'staff_role',
  'category',
];

export function needsUpgrade(setup: SetupChecklistType): boolean {
  return (
    setup.verified_guild.reason === 'unverified_guild' ||
    (setup.server_bits.status === 'missing' &&
      (setup.server_bits.reason ?? '').startsWith('missing: '))
  );
}

export function SetupChecklist({
  setup,
  canManage,
  onUpgrade,
  upgradeDisabled,
}: {
  setup: SetupChecklistType;
  canManage: boolean;
  onUpgrade: () => void;
  upgradeDisabled: boolean;
}) {
  return (
    <div data-testid="org-dsm-setup" className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">Setup</h3>
      <ul className="flex flex-col gap-1 text-sm">
        {ORDER.map((key) => {
          const item = setup[key];
          const ok = item.status === 'ok';
          const reason = ok ? null : setupReasonText(item.reason);
          return (
            <li
              key={key}
              data-testid={`org-dsm-setup-${key}`}
              data-status={item.status}
              className="flex items-start gap-2"
            >
              {ok ? (
                <CheckCircle2
                  className="mt-0.5 size-4 shrink-0 text-success"
                  aria-label="Done"
                />
              ) : (
                <XCircle
                  className="mt-0.5 size-4 shrink-0 text-destructive"
                  aria-label="Missing"
                />
              )}
              <span>
                {SETUP_LABELS[key]}
                {reason && (
                  <span className="text-muted-foreground">: {reason}</span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      {canManage && needsUpgrade(setup) && (
        <div>
          <PrimaryButton
            type="button"
            size="sm"
            data-testid="org-dsm-upgrade"
            disabled={upgradeDisabled}
            title={
              upgradeDisabled ? 'Save or discard your changes first' : undefined
            }
            onClick={onUpgrade}
          >
            {COPY.grant}
          </PrimaryButton>
        </div>
      )}
    </div>
  );
}
