import { UserPlus } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';

import type { SearchUserResult } from '~/components/api/api';
import { SignupAdmissionError } from '~/components/api/eventsAPI';
import { Badge } from '~/components/ui/badge';
import { CancelButton, SecondaryButton } from '~/components/ui/buttons';
import { brandDialogPanel } from '~/components/ui/buttons/styles';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { DisplayName } from '~/components/user/avatar';
import { UserPicker } from '~/components/user/search';
import { UserStrip } from '~/components/user/UserStrip';
import { useOnBehalfSignupMutation } from '~/hooks/useEvent';
import { useUserSearch } from '~/hooks/useUserSearch';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';

import type {
  EligibilityReason,
  EventSignupType,
  EventStaffUser,
  EventType,
} from './schemas';
import { SignupFeedbackDialog } from './SignupFeedbackDialog';
import { isRemovedSignup } from './signupPartitions';

const log = getLogger('events.onBehalfSignup');

type Candidate = SearchUserResult & { pk: number };

interface Refusal {
  name: string;
  reasons: EligibilityReason[];
}

export interface OnBehalfSignupPickerProps {
  event: EventType;
  signups: EventSignupType[];
  currentUserPk: number;
  host?: EventStaffUser | null;
  /** Open the picker on mount (Discord deep link); `onOpenRequestHandled` clears it. */
  openRequested?: boolean;
  onOpenRequestHandled?: () => void;
}

/** "Sign up a member": pick an org member and RSVP them; refusals name the member. */
export function OnBehalfSignupPicker({
  event,
  signups,
  currentUserPk,
  host,
  openRequested = false,
  onOpenRequestHandled,
}: OnBehalfSignupPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<Candidate | null>(null);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const signup = useOnBehalfSignupMutation(event.id ?? 0);

  useEffect(() => {
    if (!openRequested) return;
    log.info('On-behalf picker opened from link', { eventId: event.id });
    setOpen(true);
    onOpenRequestHandled?.();
  }, [openRequested, onOpenRequestHandled, event.id]);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setPicked(null);
  }, [open]);

  const search = useUserSearch(query, {
    orgId: event.organization,
    membersOnly: true,
    enabled: open,
  });

  useEffect(() => {
    if (search.status === 'error')
      log.error('Member search failed', { error: search.error });
  }, [search.status, search.error]);

  const signedUp = useMemo(
    () =>
      new Set(
        signups.filter((s) => !isRemovedSignup(s.status)).map((s) => s.user),
      ),
    [signups],
  );

  const candidates = useMemo<Candidate[]>(
    () =>
      search.results.filter(
        (u): u is Candidate => u.pk != null && u.pk !== currentUserPk,
      ),
    [search.results, currentUserPk],
  );

  const pickedName = picked ? DisplayName(picked) : '';

  const submit = async () => {
    if (!picked || signup.isPending) return;
    log.info('On-behalf signup requested', {
      eventId: event.id,
      targetUserId: picked.pk,
    });
    try {
      await signup.mutateAsync(picked.pk);
      toast.success(`Signed up ${pickedName}`);
      setOpen(false);
    } catch (error) {
      if (error instanceof SignupAdmissionError) {
        log.warn('On-behalf signup refused', {
          eventId: event.id,
          codes: error.reasons.map((r) => r.code),
        });
        setOpen(false);
        setRefusal({ name: pickedName, reasons: error.reasons });
        return;
      }
      log.warn('On-behalf signup failed', { error: extractApiError(error) });
      toast.error(extractApiError(error) ?? `Couldn't sign up ${pickedName}`);
    }
  };

  return (
    <>
      <SecondaryButton
        size="sm"
        onClick={() => setOpen(true)}
        data-testid="on-behalf-signup-open"
      >
        <UserPlus className="h-4 w-4 mr-1" />
        Sign up a member
      </SecondaryButton>

      {picked ? (
        <ConfirmDialog
          open={open}
          onOpenChange={setOpen}
          title="Sign up a member"
          description={`Sign up ${pickedName} for ${event.name}? They'll get a message saying you signed them up.`}
          contentTestId="on-behalf-signup-dialog"
          confirmTestId="on-behalf-signup-confirm"
          cancelTestId="on-behalf-signup-cancel"
          confirmLabel="Sign up"
          isLoading={signup.isPending}
          confirmDisabled={signup.isPending}
          closeOnConfirm={false}
          onConfirm={submit}
          bodyContent={
            <UserStrip
              user={picked}
              organizationId={event.organization}
              showBorder={false}
              className={brandDialogPanel}
              data-testid="on-behalf-signup-target"
              actionSlot={
                <SecondaryButton
                  size="sm"
                  data-testid="on-behalf-signup-change"
                  onClick={() => setPicked(null)}
                  disabled={signup.isPending}
                >
                  Change
                </SecondaryButton>
              }
            />
          }
        />
      ) : (
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent data-testid="on-behalf-signup-dialog">
            <DialogHeader>
              <DialogTitle>Sign up a member</DialogTitle>
              <DialogDescription>
                They must meet every signup rule for this event.
              </DialogDescription>
            </DialogHeader>
            <UserPicker
              query={query}
              onQueryChange={setQuery}
              results={candidates}
              status={search.status}
              onSelect={setPicked}
              isDisabled={(u) => signedUp.has(u.pk)}
              renderBadge={(u) =>
                signedUp.has(u.pk) ? (
                  <Badge variant="outline">already signed up</Badge>
                ) : null
              }
              placeholder="Search members by name"
              ariaLabel="Search for the member to sign up"
              emptyMessage="No members match."
              errorMessage={extractApiError(search.error) ?? 'Search failed'}
              listClassName="max-h-72"
              testIds={{
                input: 'on-behalf-signup-search',
                results: 'on-behalf-signup-results',
                option: (u) => `on-behalf-signup-option-${u.pk}`,
                hint: 'on-behalf-signup-hint',
                empty: 'on-behalf-signup-empty',
                error: 'on-behalf-signup-error',
              }}
            />
            <DialogFooter>
              <CancelButton onClick={() => setOpen(false)}>Cancel</CancelButton>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}

      <SignupFeedbackDialog
        open={refusal !== null}
        mode="refused"
        reasons={refusal?.reasons ?? []}
        host={host}
        title={refusal ? `We couldn't sign up ${refusal.name}` : undefined}
        description={
          refusal
            ? `${refusal.name} needs to fix the items below before they can be signed up.`
            : undefined
        }
        onOpenChange={(next) => {
          if (!next) setRefusal(null);
        }}
      />
    </>
  );
}
