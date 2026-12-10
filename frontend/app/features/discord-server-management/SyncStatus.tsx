import { formatDistanceToNow } from 'date-fns';
import { useState } from 'react';
import { toast } from 'sonner';
import { z } from 'zod';
import { SecondaryButton } from '~/components/ui/buttons';
import { permissionLabel } from '~/features/discord-permissions/copy';
import type { PermissionQuery } from '~/features/discord-permissions/queries';
import { RecheckPermissionsButton } from '~/features/discord-permissions/RecheckPermissionsButton';
import { COPY, errorText, SYNC_STATE_TEXT } from './copy';
import { useSyncNow } from './queries';
import {
  ACTIVE_SYNC_STATES,
  type SyncStatus as SyncStatusType,
} from './schemas';

const count = z.number().int().nonnegative().optional().catch(undefined);
const issue = z
  .object({ code: z.string(), target: z.string().optional() })
  .passthrough();

export const SyncSummarySchema = z
  .object({
    added: count,
    removed: count,
    skipped_unlinked: count,
    skipped_unverified_link: count,
    skipped_not_in_guild: count,
    reason: z.string().nullish().catch(null),
    stopped: z.string().nullish().catch(null),
    errors: z.array(issue).optional().catch([]),
    blockers: z.array(issue).optional().catch([]),
    holders_remaining: z
      .object({ admin: z.number().int(), staff: z.number().int() })
      .nullish()
      .catch(null),
  })
  .passthrough();

export type SyncSummary = z.infer<typeof SyncSummarySchema>;

export function parseSummary(summary: Record<string, unknown>): SyncSummary {
  const parsed = SyncSummarySchema.safeParse(summary);
  return parsed.success ? parsed.data : {};
}

export function holdersLeft(summary: SyncSummary): number | null {
  const holders = summary.holders_remaining;
  return holders ? holders.admin + holders.staff : null;
}

function issueText(code: string): string {
  return code.replaceAll('_', ' ');
}

export function SyncStatus({
  orgId,
  sync,
  canManage,
  checks,
}: {
  orgId: number;
  sync: SyncStatusType;
  canManage: boolean;
  checks: PermissionQuery;
}) {
  const syncNow = useSyncNow(orgId);
  const [open, setOpen] = useState(false);
  const summary = parseSummary(sync.summary);
  const active = ACTIVE_SYNC_STATES.includes(sync.state);
  const finished = sync.finished_at ? new Date(sync.finished_at) : null;
  const when =
    finished && Number.isFinite(finished.getTime())
      ? formatDistanceToNow(finished, { addSuffix: true })
      : null;
  const skipped =
    (summary.skipped_unlinked ?? 0) +
    (summary.skipped_unverified_link ?? 0) +
    (summary.skipped_not_in_guild ?? 0);
  const terminal = ['ok', 'partial', 'failed'].includes(sync.state);
  const errors = summary.errors ?? [];
  const blockers = summary.blockers ?? [];
  const hasDetails =
    terminal && (skipped > 0 || errors.length || blockers.length);

  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">{COPY.sync}</h3>
      <p
        className="text-sm"
        role="status"
        data-testid="org-dsm-sync-status"
        data-state={sync.state}
      >
        {SYNC_STATE_TEXT[sync.state]}
        {terminal && when ? ` ${when}` : ''}
        {sync.state === 'failed' && summary.reason
          ? `: ${issueText(summary.reason)}`
          : ''}
        {terminal && sync.state !== 'failed'
          ? ` · ${summary.added ?? 0} added · ${summary.removed ?? 0} removed · ${skipped} skipped`
          : ''}
      </p>
      <div className="flex flex-wrap gap-2">
        {canManage && (
          <SecondaryButton
            type="button"
            size="sm"
            data-testid="org-dsm-sync-now"
            disabled={active || syncNow.isPending}
            onClick={() =>
              syncNow.mutate(undefined, {
                onSuccess: () => toast.success('Sync queued'),
                onError: (err) => toast.error(errorText(err, 'Could not sync')),
              })
            }
          >
            {COPY.syncNow}
          </SecondaryButton>
        )}
        <RecheckPermissionsButton
          onRecheck={checks.recheck}
          isRechecking={checks.isRechecking}
          data-testid="org-dsm-recheck"
        />
        {hasDetails ? (
          <SecondaryButton
            type="button"
            size="sm"
            aria-expanded={open}
            data-testid="org-dsm-sync-details-toggle"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? 'Hide details' : 'Details'}
          </SecondaryButton>
        ) : null}
      </div>
      {open && hasDetails ? (
        <div
          className="flex flex-col gap-1 text-sm text-muted-foreground"
          data-testid="org-dsm-sync-details"
        >
          {(summary.skipped_unlinked ?? 0) > 0 && (
            <p>{summary.skipped_unlinked} without a linked Discord account</p>
          )}
          {(summary.skipped_unverified_link ?? 0) > 0 && (
            <p>
              {summary.skipped_unverified_link} with an unverified Discord link
            </p>
          )}
          {(summary.skipped_not_in_guild ?? 0) > 0 && (
            <p>{summary.skipped_not_in_guild} not in the server</p>
          )}
          {blockers.map((b, i) => (
            <p key={`b-${i}`}>Blocked: {permissionLabel(b.code)}</p>
          ))}
          {errors.map((e, i) => (
            <p key={`e-${i}`}>
              Error: {issueText(e.code)}
              {e.target ? ` (${e.target})` : ''}
            </p>
          ))}
        </div>
      ) : null}
    </div>
  );
}
