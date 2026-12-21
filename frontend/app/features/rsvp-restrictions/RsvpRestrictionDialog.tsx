import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useMemo } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { Textarea } from '~/components/ui/textarea';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import type { UserRef } from '~/lib/userDisplayName';
import { formatRestrictionDate, restrictionTitle } from './format';
import {
  useMemberRsvpRestrictions,
  useRsvpRestrictionMutations,
} from './queries';
import {
  addRestrictionFormSchema,
  RESTRICTION_REASON_MAX,
  toAddBody,
  type AddRestrictionForm,
  type RestrictionRow,
} from './schemas';

const log = getLogger('RsvpRestrictionDialog');

const EMPTY: AddRestrictionForm = { reason: '', expires_at: '' };

function Person({ user }: { user: UserRef | null }) {
  if (!user) return <span>someone</span>;
  return (
    <span className="inline-flex items-center gap-1 align-middle">
      <UserAvatar user={user} size="xs" />
      {DisplayName(user)}
    </span>
  );
}

function status(row: RestrictionRow): string {
  if (row.active) return restrictionTitle(row.expires_at);
  if (row.lifted_at) return `Lifted ${formatRestrictionDate(row.lifted_at)}`;
  return row.expires_at
    ? `Expired ${formatRestrictionDate(row.expires_at)}`
    : 'Ended';
}

function History({ rows }: { rows: RestrictionRow[] }) {
  if (rows.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">No restrictions so far.</p>
    );
  }
  return (
    <ul className="flex flex-col gap-2" data-testid="rsvp-restriction-history">
      {rows.map((row) => (
        <li
          key={row.id}
          data-testid={`rsvp-restriction-row-${row.id}`}
          data-active={row.active}
          className="flex flex-col gap-1 rounded-md border border-border p-2 text-sm"
        >
          <p className="whitespace-pre-wrap break-words">{row.reason}</p>
          <p className="text-xs text-muted-foreground">
            Added {formatRestrictionDate(row.created_at)} by{' '}
            <Person user={row.created_by as UserRef | null} />
          </p>
          <p className="text-xs text-muted-foreground">
            {status(row)}
            {row.lifted_by && (
              <>
                {' '}
                by <Person user={row.lifted_by as UserRef | null} />
              </>
            )}
          </p>
        </li>
      ))}
    </ul>
  );
}

export interface RsvpRestrictionDialogProps {
  orgId: number;
  user: UserRef & { pk: number };
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** Add or lift a member's RSVP restriction, with the full history. */
export function RsvpRestrictionDialog({
  orgId,
  user,
  open,
  onOpenChange,
}: RsvpRestrictionDialogProps) {
  const query = useMemberRsvpRestrictions(orgId, user.pk, open);
  const { add, lift } = useRsvpRestrictionMutations(orgId, user.pk);
  const schema = useMemo(() => addRestrictionFormSchema(), []);
  const form = useForm<AddRestrictionForm>({
    resolver: zodResolver(schema),
    defaultValues: EMPTY,
  });

  useEffect(() => {
    if (open) form.reset(EMPTY);
  }, [open, form]);

  const active = query.data?.active ?? null;
  const name = DisplayName(user);

  const onAdd = async (values: AddRestrictionForm) => {
    try {
      await add.mutateAsync(toAddBody(values));
      toast.success(`${name} can now only sign up as Maybe`);
      onOpenChange(false);
    } catch (err) {
      log.error('Adding RSVP restriction failed', {
        orgId,
        userId: user.pk,
        err,
      });
      toast.error(extractApiError(err) || 'Could not add the restriction.');
    }
  };

  const onLift = async () => {
    if (!active) return;
    try {
      await lift.mutateAsync(active.id);
      toast.success(`Lifted ${name}'s RSVP restriction`);
      onOpenChange(false);
    } catch (err) {
      log.error('Lifting RSVP restriction failed', {
        orgId,
        userId: user.pk,
        err,
      });
      toast.error(extractApiError(err) || 'Could not lift the restriction.');
    }
  };

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`RSVP restriction: ${name}`}
      description="Restricted members are handled by each event's restricted members setting. Existing sign-ups are not changed."
      submitLabel={active ? 'Lift restriction' : 'Add restriction'}
      isSubmitting={add.isPending || lift.isPending}
      showFooter={query.isSuccess}
      onSubmit={
        !query.isSuccess
          ? () => undefined
          : active
            ? onLift
            : form.handleSubmit(onAdd)
      }
      submitTestId="rsvp-restriction-submit"
      data-testid="rsvp-restriction-dialog"
    >
      <div className="flex flex-col gap-4">
        {!query.isSuccess ? (
          <p className="text-sm text-muted-foreground">
            {query.isError ? 'Could not load restrictions.' : 'Loading…'}
          </p>
        ) : active ? (
          <div
            className="rounded-md border border-warning/30 bg-warning/10 p-3 text-sm"
            data-testid="rsvp-restriction-active"
          >
            <p className="font-medium">{restrictionTitle(active.expires_at)}</p>
            <p className="whitespace-pre-wrap break-words text-muted-foreground">
              {active.reason}
            </p>
          </div>
        ) : (
          <Form {...form}>
            <FormField
              control={form.control}
              name="reason"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Reason</FormLabel>
                  <FormControl>
                    <Textarea
                      data-testid="rsvp-restriction-reason"
                      maxLength={RESTRICTION_REASON_MAX}
                      {...field}
                    />
                  </FormControl>
                  <FormDescription>Only staff see this.</FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="expires_at"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Ends (optional)</FormLabel>
                  <FormControl>
                    <Input
                      type="datetime-local"
                      data-testid="rsvp-restriction-expires"
                      {...field}
                    />
                  </FormControl>
                  <FormDescription>
                    Leave empty to keep it until lifted.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />
          </Form>
        )}
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">History</h3>
          {query.isSuccess && <History rows={query.data.history} />}
        </div>
      </div>
    </FormDialog>
  );
}
