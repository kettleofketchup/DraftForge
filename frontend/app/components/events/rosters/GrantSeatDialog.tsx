import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import type { EventSignupType } from '~/components/events/schemas';
import { Badge } from '~/components/ui/badge';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { DisplayName } from '~/components/user/avatar';
import { UserPicker } from '~/components/user/search';
import type { UserType } from '~/components/user/types';
import { filterUsers } from '~/lib/userSearch';
import {
  grantSeatFormSchema,
  isMaybeSignup,
  seatName,
  type GrantSeatFormValues,
  type SeatLike,
} from './seats';

export interface GrantCandidate {
  signup: EventSignupType;
  user: UserType;
}

const GROUPS: { heading: string; statuses: readonly string[] }[] = [
  { heading: 'Waitlist', statuses: ['waitlisted'] },
  {
    heading: 'Signed up',
    statuses: ['rsvp', 'pending_approval', 'approved', 'confirmed'],
  },
  { heading: 'Maybe', statuses: ['tentative'] },
];

/** Staff pick a signed-up member for a reserved, captain or held seat. */
export function GrantSeatDialog({
  open,
  onOpenChange,
  seat,
  candidates,
  submitting,
  onGrant,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  seat: SeatLike | null;
  candidates: GrantCandidate[];
  submitting: boolean;
  onGrant: (values: GrantSeatFormValues) => Promise<boolean>;
}) {
  const form = useForm<GrantSeatFormValues>({
    resolver: zodResolver(grantSeatFormSchema),
    mode: 'onChange',
    defaultValues: { reason: '' },
  });
  const [query, setQuery] = useState('');
  const { reset } = form;
  useEffect(() => {
    reset({ reason: '' });
    setQuery('');
  }, [open, seat?.id, reset]);

  const byPk = useMemo(
    () => new Map(candidates.map((c) => [c.user.pk, c.signup])),
    [candidates],
  );
  const groups = useMemo(() => {
    const users = filterUsers(
      candidates.map((c) => c.user),
      query,
    );
    return GROUPS.map(({ heading, statuses }) => ({
      heading,
      users: users.filter((u) => {
        const signup = u.pk != null ? byPk.get(u.pk) : undefined;
        return signup !== undefined && statuses.includes(signup.status);
      }),
    })).filter((group) => group.users.length > 0);
  }, [candidates, query, byPk]);

  const picked = form.watch('signup_id');
  const pickedUser = candidates.find((c) => c.signup.id === picked)?.user;
  const valid = grantSeatFormSchema.safeParse(form.watch()).success;

  const submit = form.handleSubmit(async (values) => {
    if (await onGrant(values)) onOpenChange(false);
  });

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={seat ? `Grant ${seatName(seat)} seat` : 'Grant seat'}
      description="The member takes this seat and leaves their place; the next member in line fills any seat they free."
      confirmLabel="Grant seat"
      isLoading={submitting}
      confirmDisabled={!valid || submitting}
      closeOnConfirm={false}
      onConfirm={() => submit()}
      contentTestId="grant-seat-dialog"
      confirmTestId="grant-seat-confirm"
      bodyContent={
        <Form {...form}>
          <div className="flex flex-col gap-4">
            <FormField
              control={form.control}
              name="signup_id"
              render={() => (
                <FormItem>
                  <FormLabel>
                    Member
                    {pickedUser ? (
                      <span
                        className="ml-2 font-normal text-muted-foreground"
                        data-testid="grant-seat-picked"
                      >
                        {DisplayName(pickedUser)}
                      </span>
                    ) : null}
                  </FormLabel>
                  <UserPicker
                    query={query}
                    onQueryChange={setQuery}
                    groups={groups}
                    onSelect={(user) => {
                      const signup =
                        user.pk != null ? byPk.get(user.pk) : undefined;
                      if (signup)
                        form.setValue('signup_id', signup.id, {
                          shouldValidate: true,
                        });
                    }}
                    renderBadge={(user) => {
                      const signup =
                        user.pk != null ? byPk.get(user.pk) : undefined;
                      return signup &&
                        !seat?.maybe_allowed &&
                        isMaybeSignup(signup) ? (
                        <Badge
                          variant="outline"
                          data-testid={`grant-seat-maybe-${user.pk}`}
                        >
                          Maybe
                        </Badge>
                      ) : null;
                    }}
                    placeholder="Search signed-up members"
                    emptyMessage="No signed-up member matches."
                    className="rounded-md border"
                    listClassName="max-h-56"
                    testIds={{
                      input: 'grant-seat-search',
                      option: (u) => `grant-seat-option-${u.pk}`,
                    }}
                  />
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="reason"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Reason (recorded in signup history)</FormLabel>
                  <FormControl>
                    <Input {...field} data-testid="grant-seat-reason" />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
          </div>
        </Form>
      }
    />
  );
}
