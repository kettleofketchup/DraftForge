import { useNavigate, useParams } from 'react-router';
import { getEvent } from '~/components/api/api';
import { generateMeta } from '~/lib/seo';
import type { EventSSR } from '~/lib/ssr-types';
import type { Route } from './+types/event';

export async function loader({ params }: Route.LoaderArgs) {
  const { fetchSSR } = await import('~/lib/ssr.server');
  const event = await fetchSSR<EventSSR>(`/events/${params.eventId}/ssr/`);
  return { event };
}

export async function clientLoader({ params }: Route.ClientLoaderArgs) {
  const id = params.eventId ? parseInt(params.eventId, 10) : null;
  if (!id) return { event: null };

  try {
    const event = await getEvent(id);
    return { event };
  } catch {
    return { event: null };
  }
}

export function meta({ data }: Route.MetaArgs) {
  const event = data?.event as EventSSR | null;

  if (event?.name) {
    const orgName = event.org_name ? ` by ${event.org_name}` : '';
    return generateMeta({
      title: event.name,
      description: `${event.name}${orgName} — Event details and signups on DraftForge`,
      url: `/events/${event.id}`,
    });
  }

  return generateMeta({
    title: 'Event',
    description: 'Event details and signups',
  });
}

import { Bell, BellOff, Building2, Clock, Loader2, Repeat } from 'lucide-react';
import { useCallback, useMemo, useState } from 'react';
import { toast } from 'sonner';

import { useQueryClient } from '@tanstack/react-query';
import { EventStateBadge } from '~/components/events';
import { EditEventModal } from '~/components/events/EditEventModal';
import { EventAdminActions } from '~/components/events/EventAdminActions';
import { canCompleteEvent } from '~/components/events/eventCompletion';
import { EventDiscordTab } from '~/components/events/EventDiscordTab';
import { EventOpsNoticesSlot } from '~/components/events/EventOpsNoticesSlot';
import { EventSignupModal } from '~/components/events/EventSignupModal';
import { fastPathSignup } from '~/components/events/EventSignupModal/fastPathSignup';
import { EventStaffSection } from '~/components/events/EventStaffCard';
import {
  eventTabOptions,
  resolveEventTab,
} from '~/components/events/eventTabs';
import { MySignupActions } from '~/components/events/MySignupActions';
import { OnBehalfSignupPicker } from '~/components/events/OnBehalfSignupPicker';
import { EventDetailsTab } from '~/components/events/page/EventDetailsTab';
import { EventSignupsTab } from '~/components/events/page/EventSignupsTab';
import type {
  EligibilityReason,
  EventSignupType,
  HistorySubject,
} from '~/components/events/schemas';
import { EventState } from '~/components/events/schemas';
import { SignupFeedbackDialog } from '~/components/events/SignupFeedbackDialog';
import { SignupHistorySection } from '~/components/events/SignupHistorySection';
import {
  historySubjectFor,
  SignupHistorySheet,
} from '~/components/events/SignupHistorySheet';
import { partitionSignups } from '~/components/events/signupPartitions';
import {
  signupsAccepting,
  signupsManageable,
} from '~/components/events/signupWindow';
import {
  SignupWindowNotice,
  useOwnSignupOpening,
} from '~/components/events/SignupWindowNotice';
import { SubscriberList } from '~/components/events/SubscriberList';
import { TransferSpotDialog } from '~/components/events/TransferSpotDialog';
import { useOnBehalfDeepLink } from '~/components/events/useOnBehalfDeepLink';
import { useSignupPrecheck } from '~/components/events/useSignupPrecheck';
import { toGameType } from '~/components/game/constants';
import { useOrganization } from '~/components/organization';
import {
  orgUsersQueryKey,
  useOrgUsersQuery,
} from '~/components/organization/hooks/useOrgUsersQuery';
import { Badge } from '~/components/ui/badge';
import {
  HighlightButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import {
  EntityBreadcrumb,
  type BreadcrumbSegment,
} from '~/components/ui/entity-breadcrumb';
import { PageHeader } from '~/components/ui/page-header';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs';
import { EventConductSection, useEventConduct } from '~/features/conduct';
import {
  EventLeadershipBanner,
  EventLeadershipSection,
} from '~/features/leadership';
import {
  removeFeatureQueries,
  useOrgFeatureAccess,
} from '~/features/org-features';
import { canPromoteEvent, PromoteEventButton } from '~/features/promotion';
import { useRsvpRestrictionLookup } from '~/features/rsvp-restrictions';
import { FriendIdDialog, useSetMyFriendId } from '~/features/signup-friend-id';
import { useSurveyAccess } from '~/features/surveys/access';
import { EventSurveySelection } from '~/features/surveys/components/EventSurveySelection';
import {
  removeSignupHistoryQueries,
  useEvent,
  useEventActionMutation,
  useEventRepeater,
  useEventSignups,
  useEventSignupUsers,
  useRepeaterSubscriptionMutation,
  useSignupActionMutations,
  useSignupMutation,
} from '~/hooks/useEvent';
import { useProvideGameType } from '~/hooks/useGameType';
import { useMemberAccess } from '~/hooks/useMemberAccess';
import { usePageNav } from '~/hooks/usePageNav';
import {
  useIsOrganizationAdmin,
  useIsOrganizationStaff,
} from '~/hooks/usePermissions';
import { useUserDotaProfile } from '~/hooks/useUserProfile';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserStore } from '~/store/userStore';

const log = getLogger('EventPage');

export default function EventPage() {
  const { eventId, tab } = useParams<{ eventId: string; tab?: string }>();
  const navigate = useNavigate();
  const id = eventId ? parseInt(eventId, 10) : null;

  const { data: event, isLoading, error } = useEvent(id);
  const { data: signups } = useEventSignups(id);
  useEventSignupUsers(signups, undefined, toGameType(event?.game_type));
  const currentUser = useUserStore((state) => state.currentUser);
  const ownSignupOpening = useOwnSignupOpening(event);
  const onBehalfLink = useOnBehalfDeepLink();

  const [activeTab, setActiveTab] = useState(tab || 'details');
  const [showRollCallConfirm, setShowRollCallConfirm] = useState(false);
  const [showReopenConfirm, setShowReopenConfirm] = useState(false);
  const [showCancelRsvpConfirm, setShowCancelRsvpConfirm] = useState(false);
  const [showTransferDialog, setShowTransferDialog] = useState(false);
  const [showMyFriendIdDialog, setShowMyFriendIdDialog] = useState(false);
  const [transferGiver, setTransferGiver] = useState<EventSignupType | null>(
    null,
  );
  const [showEditModal, setShowEditModal] = useState(false);
  const [signupModal, setSignupModal] = useState<{
    open: boolean;
    intent: 'rsvp' | 'tentative';
  }>({
    open: false,
    intent: 'rsvp',
  });

  // Fetch the specific org for this event (needed for org logo and discord server id)
  const { organization: eventOrg, refetch: refetchEventOrg } = useOrganization(
    event?.organization ?? undefined,
  );
  // Running an event does not grant organization or series permissions.
  const isAdmin = event?.user_can_manage ?? false;
  const canManageChannels = event?.can_manage_discord_channels ?? false;
  const eventOrgAccess = useOrgFeatureAccess(eventOrg ?? undefined);
  const surveyAccess = useSurveyAccess(eventOrg, event?.organization);
  const isEventOrgAdmin = useIsOrganizationAdmin(eventOrg);
  const isEventOrgStaff = useIsOrganizationStaff(eventOrg);
  const canComplete = canCompleteEvent(event, eventOrgAccess);
  const { memberFor: conductMemberFor } = useEventConduct(
    event,
    eventOrg,
    eventOrgAccess,
  );
  const restrictionFor = useRsvpRestrictionLookup(
    event?.organization,
    isEventOrgStaff,
  );
  const showCompletePointsNote =
    eventOrgAccess.canViewContributions ||
    eventOrgAccess.canManageContributions;

  useProvideGameType(event ? toGameType(event.game_type) : null);

  // Mutations
  const queryClient = useQueryClient();

  // Populate the org users cache so signup rows read per-org MMR via
  // selectOrgMmr; viewers without member access fall back to signup.org_user_mmr.
  const eventOrgPk = event?.organization ?? null;
  const onMemberViewerChange = useCallback(() => {
    if (id) removeSignupHistoryQueries(queryClient, id);
    if (!eventOrgPk) return;
    // Remove, not reset: this runs before useQuery applies enabled=false, so a
    // reset would refetch the members list as the new (possibly anonymous) viewer.
    queryClient.removeQueries({ queryKey: orgUsersQueryKey(eventOrgPk) });
    useUserCacheStore.getState().dropScoped({ orgId: eventOrgPk });
    removeFeatureQueries(queryClient, eventOrgPk);
    queryClient.invalidateQueries({ queryKey: ['event', id] });
    queryClient.invalidateQueries({ queryKey: ['event-signups', id] });
    refetchEventOrg();
  }, [eventOrgPk, id, queryClient, refetchEventOrg]);
  const { canView: canViewOrgMembers, settled: orgMemberAccessSettled } =
    useMemberAccess(eventOrg, onMemberViewerChange);
  useOrgUsersQuery(eventOrgPk, {
    enabled: orgMemberAccessSettled && !!canViewOrgMembers,
  });
  const signupMutation = useSignupMutation(id ?? 0);
  const [signupFeedback, setSignupFeedback] = useState<{
    eventId: number;
    mode: 'refused' | 'pending';
    reasons: EligibilityReason[];
  } | null>(null);
  const actions = useEventActionMutation(id ?? 0);
  const signupActions = useSignupActionMutations(id ?? 0);
  const setMyFriendId = useSetMyFriendId(id ?? 0, event?.organization);

  // Fresh dota profile for the skip-the-form fast path. Profiles are org-scoped
  // (PlayerDotaProfile hangs off OrgUser), so the hook needs the event's org.
  // Backed by GET /api/organizations/<orgId>/my-dota-profile/. The signup
  // mutation invalidates this query on success so the next read is fresh.
  // Disabled until the event loads; the hook returns isPending until then,
  // which we use below for trigger gating.
  const profileQuery = useUserDotaProfile(currentUser?.pk, event?.organization);
  const profile = profileQuery.data;
  const profileLoaded =
    profileQuery.status === 'success' || profileQuery.status === 'error';

  const signupPrecheck = useSignupPrecheck(event);
  const { precheck } = signupPrecheck;
  const trySignup = useCallback(
    async (intent: 'rsvp' | 'tentative') => {
      if (!event) return;
      await fastPathSignup({
        event,
        intent,
        profile,
        precheck: () => precheck(intent),
        steamGate: {
          steamAccountId: currentUser?.steam_account_id,
          steamAccountNotFound: currentUser?.steam_account_not_found,
        },
        signup: signupMutation.mutateAsync,
        refetchProfile: profileQuery.refetch,
        openModal: (i) => setSignupModal({ open: true, intent: i }),
        showFeedback: (mode, reasons) =>
          setSignupFeedback({ eventId: event.id, mode, reasons }),
        toastSuccess: toast.success,
        toastError: toast.error,
      });
    },
    [
      event,
      profile,
      precheck,
      profileQuery.refetch,
      signupMutation.mutateAsync,
      currentUser?.steam_account_id,
      currentUser?.steam_account_not_found,
    ],
  );

  // Repeater subscription state
  const repeaterId = event?.event_repeater;
  const { data: repeaterData } = useEventRepeater(
    repeaterId && currentUser ? repeaterId : null,
  );
  const isSubscribed = repeaterData?.is_subscribed ?? false;

  const { subscribe: subscribeMutation, unsubscribe: unsubscribeMutation } =
    useRepeaterSubscriptionMutation();

  const breadcrumbSegments = useMemo((): BreadcrumbSegment[] => {
    if (!event) return [];
    const segments: BreadcrumbSegment[] = [];

    if (event.organization_name && event.organization) {
      segments.push({
        type: 'organization',
        label: event.organization_name,
        href: `/organizations/${event.organization}`,
      });
    }

    if (event.event_repeater && event.event_repeater_name) {
      segments.push({
        type: 'event-series',
        label: event.event_repeater_name,
      });
    }

    segments.push({
      type: 'event',
      label: event.name,
    });

    return segments;
  }, [event]);

  const mySignup = useMemo(() => {
    if (!signups || !currentUser?.pk) return undefined;
    return signups.find(
      (s) =>
        Number(s.user) === Number(currentUser.pk) &&
        s.status !== 'cancelled' &&
        s.status !== 'rejected',
    );
  }, [signups, currentUser?.pk]);

  const {
    active: activeSignups,
    tentative: tentativeSignups,
    waitlisted: waitlistedSignups,
    removed: removedSignups,
  } = useMemo(() => partitionSignups(signups ?? []), [signups]);

  const handleTabChange = useCallback(
    (newTab: string) => {
      setActiveTab(newTab);
      navigate(`/events/${eventId}/${newTab}`);
    },
    [eventId, navigate],
  );

  // Mobile tab nav goes through usePageNav → centered navbar dropdown.
  const pageNavOptions = useMemo(
    () =>
      eventTabOptions(
        isAdmin,
        {
          active: activeSignups.length,
          tentative: tentativeSignups.length,
          waitlisted: waitlistedSignups.length,
          removed: removedSignups.length,
        },
        canManageChannels,
      ),
    [
      isAdmin,
      canManageChannels,
      activeSignups.length,
      tentativeSignups.length,
      waitlistedSignups.length,
      removedSignups.length,
    ],
  );
  const shownTab = event
    ? resolveEventTab(activeTab, isAdmin, canManageChannels)
    : activeTab;
  usePageNav(event ? pageNavOptions : null, shownTab, handleTabChange);

  const [historyFor, setHistoryFor] = useState<HistorySubject | null>(null);
  const historyMemberOptions = useMemo(() => {
    const byUser = new Map<number, EventSignupType>();
    for (const s of signups ?? []) byUser.set(s.user, s);
    return [...byUser.values()].map((s) => ({
      user_id: s.user,
      user: historySubjectFor(s),
    }));
  }, [signups]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error || !event) {
    return (
      <div className="text-center py-12 text-destructive">
        {error?.message || 'Event not found'}
      </div>
    );
  }

  const transferOpen =
    !!event.allow_spot_transfer &&
    (event.state === EventState.SIGNUPS_OPEN ||
      event.state === EventState.ROLL_CALL);
  const acceptingSignups = signupsAccepting(event);
  const spotTransfer = transferOpen
    ? { event, signups: signups ?? [] }
    : undefined;

  const scheduledDate = new Date(event.scheduled_at);
  const formattedDate = scheduledDate.toLocaleDateString(undefined, {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  });
  // Compact format so the date pill fits next to the state badge at 375px.
  const shortDate = scheduledDate.toLocaleDateString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  });
  const endDate = event.ends_at ? new Date(event.ends_at) : null;
  const endSameDay =
    endDate !== null && endDate.toDateString() === scheduledDate.toDateString();
  const formattedEnd = endDate
    ? endDate.toLocaleString(
        undefined,
        endSameDay
          ? { hour: 'numeric', minute: '2-digit', timeZoneName: 'short' }
          : {
              weekday: 'short',
              month: 'short',
              day: 'numeric',
              hour: 'numeric',
              minute: '2-digit',
              timeZoneName: 'short',
            },
      )
    : null;

  return (
    <div className="max-w-7xl mx-auto py-4 md:py-8 px-4 md:px-6 space-y-5 md:space-y-8">
      {/* Breadcrumb */}
      {breadcrumbSegments.length > 1 && (
        <EntityBreadcrumb segments={breadcrumbSegments} />
      )}

      {/* Page Header — compact on mobile, lg+ adds an Org/Series side rail */}
      <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-3">
        <PageHeader
          title={event.name}
          badge={
            <EventStateBadge
              state={event.state}
              data-testid="event-state-badge"
            />
          }
          subtitle={
            <Badge
              variant="secondary"
              className="flex items-center gap-1 w-fit text-xs sm:text-sm"
            >
              <Clock className="h-3 w-3" />
              <span className="sm:hidden">{shortDate}</span>
              <span className="hidden sm:inline">{formattedDate}</span>
              {formattedEnd && (
                <span
                  data-testid="event-end-time"
                  className={endSameDay ? undefined : 'hidden sm:inline'}
                >
                  – {formattedEnd}
                </span>
              )}
            </Badge>
          }
          className="lg:min-w-0 flex-1"
          data-testid="event-title"
        />
        <div className="hidden lg:flex flex-wrap items-center gap-2 shrink-0">
          {event.organization_name && (
            <div className="flex flex-col items-center gap-0.5">
              <span className="text-[10px] text-muted-foreground uppercase tracking-wider">
                Organization
              </span>
              <HighlightButton
                size="sm"
                onClick={() => navigate(`/organizations/${event.organization}`)}
                avatarUrl={eventOrg?.logo || undefined}
                avatarAlt={event.organization_name}
              >
                {!eventOrg?.logo && <Building2 className="h-4 w-4 mr-1.5" />}
                {event.organization_name}
              </HighlightButton>
            </div>
          )}
          {event.event_repeater && event.event_repeater_name && (
            <div className="flex flex-col items-center gap-0.5">
              <span className="text-[10px] text-muted-foreground uppercase tracking-wider">
                Event Series
              </span>
              <HighlightButton
                size="sm"
                data-testid="event-series-link"
                onClick={() =>
                  navigate(`/event-series/${event.event_repeater}`)
                }
              >
                <Repeat className="h-4 w-4 mr-1.5" />
                {event.event_repeater_name}
              </HighlightButton>
            </div>
          )}
        </div>
      </div>
      <div className="space-y-2 sm:space-y-4">
        {/* Row 3: Admin button group (left) + Subscribe/RSVP (right) */}
        {(isAdmin ||
          canPromoteEvent(event, eventOrgAccess) ||
          (currentUser &&
            (acceptingSignups || transferOpen || signupsManageable(event)) &&
            signups) ||
          (currentUser && ownSignupOpening) ||
          (currentUser && event.event_repeater)) && (
          <div className="flex flex-wrap items-center justify-between gap-2 sm:gap-3">
            {/* Admin actions — left side */}
            {isAdmin ? (
              <EventAdminActions
                event={event}
                actions={actions}
                onEditClick={() => setShowEditModal(true)}
                onStartRollCallClick={() => setShowRollCallConfirm(true)}
                onReopenSignupsClick={() => setShowReopenConfirm(true)}
                onOpenRollCallClick={() => navigate(`/rollcall/${eventId}`)}
                canDelete={isEventOrgStaff}
                isOrganizationAdmin={isEventOrgAdmin}
                onDelete={(options) => actions.deleteEvent.mutateAsync(options)}
                onCancel={async () => {
                  await actions.cancelEvent.mutateAsync();
                }}
                onDeleted={() => navigate('/events')}
                canComplete={canComplete}
                showCompletePointsNote={showCompletePointsNote}
                onCompleteConfirmed={async () => {
                  try {
                    await actions.completeEvent.mutateAsync();
                    toast.success('Event completed');
                  } catch (err: unknown) {
                    const status = (err as { response?: { status?: number } })
                      ?.response?.status;
                    const context = {
                      eventId: event.id,
                      status,
                      error: extractApiError(err),
                    };
                    if (status != null && status >= 400 && status < 500) {
                      log.warn('event_complete_failed', context);
                    } else {
                      log.error('event_complete_failed', context);
                    }
                    toast.error(
                      extractApiError(err) || 'Failed to complete event',
                    );
                  }
                }}
              />
            ) : (
              <div />
            )}

            {/* Right side: Subscribe + RSVP */}
            <div className="flex flex-wrap items-center gap-2">
              <PromoteEventButton event={event} access={eventOrgAccess} />
              {event.event_repeater &&
                currentUser &&
                (isSubscribed ? (
                  <SecondaryButton
                    size="sm"
                    onClick={() =>
                      unsubscribeMutation.mutate(event.event_repeater!, {
                        onSuccess: () =>
                          toast.success(
                            'Unsubscribed from event series notifications',
                          ),
                      })
                    }
                    disabled={unsubscribeMutation.isPending}
                  >
                    <BellOff className="h-4 w-4 mr-1" />
                    Unsubscribe
                  </SecondaryButton>
                ) : (
                  <PrimaryButton
                    size="sm"
                    onClick={() =>
                      subscribeMutation.mutate(event.event_repeater!, {
                        onSuccess: () =>
                          toast.success(
                            'Subscribed to event series notifications',
                          ),
                      })
                    }
                    disabled={subscribeMutation.isPending}
                  >
                    <Bell className="h-4 w-4 mr-1" />
                    Subscribe
                  </PrimaryButton>
                ))}
              {currentUser && !mySignup && (
                <SignupWindowNotice opensAt={ownSignupOpening} />
              )}
              {currentUser && signups && (
                <MySignupActions
                  mySignup={mySignup}
                  signupsOpen={
                    mySignup ? signupsManageable(event) : acceptingSignups
                  }
                  allowUserSignups={event.allow_user_signups}
                  signupDisabled={
                    !profileLoaded ||
                    signupMutation.isPending ||
                    signupPrecheck.checking
                  }
                  cancelPending={signupActions.cancel.isPending}
                  transferOpen={transferOpen && event.allow_user_signups}
                  onSignup={trySignup}
                  onCancel={() => setShowCancelRsvpConfirm(true)}
                  onTransfer={() => {
                    if (!mySignup) return;
                    setTransferGiver(mySignup);
                    setShowTransferDialog(true);
                  }}
                  onAddFriendId={
                    event.organization
                      ? () => setShowMyFriendIdDialog(true)
                      : undefined
                  }
                />
              )}
              {currentUser?.pk != null &&
                signups &&
                acceptingSignups &&
                event.allow_on_behalf_signups && (
                  <OnBehalfSignupPicker
                    event={event}
                    signups={signups}
                    currentUserPk={currentUser.pk}
                    host={event.host}
                    openRequested={onBehalfLink.requested}
                    onOpenRequestHandled={onBehalfLink.consume}
                  />
                )}
              <FriendIdDialog
                open={showMyFriendIdDialog}
                onOpenChange={setShowMyFriendIdDialog}
                title="Add Steam ID"
                description="Your signup is waiting for your Friend ID. Once it is saved, staff can approve you."
                gameType={event.game_type}
                isSaving={setMyFriendId.isPending}
                testId="my-friend-id-dialog"
                onSave={async (steamAccountId) => {
                  await setMyFriendId.mutateAsync(steamAccountId);
                  toast.success('Friend ID saved');
                }}
              />
            </div>
          </div>
        )}
      </div>

      <EventLeadershipBanner event={event} access={eventOrgAccess} />

      <div>
        <Tabs value={shownTab} onValueChange={handleTabChange}>
          {/* Below md the PageNavBar dropdown drives tab switching. */}
          <TabsList className="hidden md:inline-flex flex-wrap">
            <TabsTrigger value="details" data-testid="event-tab-details">
              Details
            </TabsTrigger>
            <TabsTrigger value="signups" data-testid="event-tab-signups">
              Signups ({activeSignups.length})
            </TabsTrigger>
            {tentativeSignups.length > 0 && (
              <TabsTrigger value="tentative" data-testid="event-tab-tentative">
                Maybe ({tentativeSignups.length})
              </TabsTrigger>
            )}
            <TabsTrigger value="waitlist" data-testid="event-tab-waitlist">
              Waitlist ({waitlistedSignups.length})
            </TabsTrigger>
            {removedSignups.length > 0 && (
              <TabsTrigger value="removed" data-testid="event-tab-removed">
                Removed ({removedSignups.length})
              </TabsTrigger>
            )}
            {(isAdmin || canManageChannels) && (
              <TabsTrigger value="discord" data-testid="event-tab-discord">
                Discord
              </TabsTrigger>
            )}
            {isAdmin && (
              <TabsTrigger value="history" data-testid="event-tab-history">
                History
              </TabsTrigger>
            )}
          </TabsList>

          <TabsContent value="details">
            <EventOpsNoticesSlot event={event} />
            <EventConductSection
              event={event}
              org={eventOrg ?? undefined}
              access={eventOrgAccess}
            />
            <EventLeadershipSection event={event} access={eventOrgAccess} />
            <EventSurveySelection eventId={event.id} access={surveyAccess} />
            <EventDetailsTab
              event={event}
              signedIn={!!currentUser?.pk}
              staff={
                <EventStaffSection
                  event={event}
                  access={eventOrgAccess}
                  hasDiscordServer={!!eventOrg?.discord_server_id}
                />
              }
            />
            {isAdmin &&
              !event.user_is_series_admin_only &&
              event.event_repeater && (
                <div className="mt-4">
                  <SubscriberList repeaterId={event.event_repeater} />
                </div>
              )}
          </TabsContent>

          <TabsContent value="signups">
            <EventSignupsTab
              signups={activeSignups}
              seatRosters={event.rosters ?? []}
              allSignups={signups ?? []}
              spotTransfer={spotTransfer}
              autoApprove={event.auto_approve}
              isAdmin={isAdmin}
              eventOnly={event.user_is_series_admin_only}
              signupActions={signupActions}
              organization={eventOrg}
              currentUserId={currentUser?.pk}
              staffReasonPolicy={event.staff_reason_policy}
              conductMemberFor={conductMemberFor}
              restrictionFor={restrictionFor}
              eventId={event.id}
              orgId={event.organization}
              hasDiscordServer={!!eventOrg?.discord_server_id}
              state={event.state}
              signupCloseMode={event.signup_close_mode}
              eventTimezone={event.timezone}
              onShowHistory={setHistoryFor}
            />
          </TabsContent>

          <TabsContent value="tentative">
            <EventSignupsTab
              signups={tentativeSignups}
              spotTransfer={spotTransfer}
              isAdmin={isAdmin}
              eventOnly={event.user_is_series_admin_only}
              signupActions={signupActions}
              organization={eventOrg}
              currentUserId={currentUser?.pk}
              staffReasonPolicy={event.staff_reason_policy}
              conductMemberFor={conductMemberFor}
              restrictionFor={restrictionFor}
              state={event.state}
              signupCloseMode={event.signup_close_mode}
              eventTimezone={event.timezone}
              onShowHistory={setHistoryFor}
            />
          </TabsContent>

          <TabsContent value="waitlist">
            <EventSignupsTab
              signups={waitlistedSignups}
              rosters={event.rosters ?? []}
              spotTransfer={spotTransfer}
              isAdmin={isAdmin}
              eventOnly={event.user_is_series_admin_only}
              signupActions={signupActions}
              organization={eventOrg}
              currentUserId={currentUser?.pk}
              staffReasonPolicy={event.staff_reason_policy}
              conductMemberFor={conductMemberFor}
              restrictionFor={restrictionFor}
              state={event.state}
              signupCloseMode={event.signup_close_mode}
              eventTimezone={event.timezone}
              onShowHistory={setHistoryFor}
            />
          </TabsContent>

          <TabsContent value="removed">
            <EventSignupsTab
              signups={removedSignups}
              isAdmin={isAdmin}
              eventOnly={event.user_is_series_admin_only}
              signupActions={signupActions}
              organization={eventOrg}
              currentUserId={currentUser?.pk}
              staffReasonPolicy={event.staff_reason_policy}
              conductMemberFor={conductMemberFor}
              state={event.state}
              signupCloseMode={event.signup_close_mode}
              eventTimezone={event.timezone}
              onShowHistory={setHistoryFor}
            />
          </TabsContent>

          {(isAdmin || canManageChannels) && (
            <TabsContent value="discord">
              <EventDiscordTab
                event={event}
                isAdmin={isAdmin}
                guildId={eventOrg?.discord_server_id ?? null}
                canCheckPermissions={isAdmin && Boolean(eventOrg)}
              />
            </TabsContent>
          )}

          {isAdmin && currentUser && (
            <TabsContent value="history">
              <SignupHistorySection
                eventId={event.id}
                isAdmin={isAdmin}
                eventTimezone={event.timezone}
                memberOptions={historyMemberOptions}
              />
            </TabsContent>
          )}
        </Tabs>
      </div>

      <SignupHistorySheet
        eventId={event.id}
        eventTimezone={event.timezone}
        isAdmin={isAdmin && !!currentUser}
        user={historyFor}
        onOpenChange={(open) => {
          if (!open) setHistoryFor(null);
        }}
      />

      {isAdmin && !event.user_is_series_admin_only && (
        <EditEventModal
          event={event}
          open={showEditModal}
          onOpenChange={setShowEditModal}
        />
      )}

      <ConfirmDialog
        open={showRollCallConfirm}
        onOpenChange={setShowRollCallConfirm}
        title="Start Roll Call"
        description={`Freeze signups and begin roll call for "${event.name}"? Players will need to be confirmed before the tournament can start.`}
        confirmLabel="Start Roll Call"
        onConfirm={async () => {
          try {
            await actions.startRollCall.mutateAsync();
            toast.success('Roll call started');
            navigate(`/rollcall/${eventId}`);
          } catch {
            toast.error('Failed to start roll call');
          }
        }}
        confirmTestId="event-rollcall-dialog-confirm"
      />

      {transferGiver && (
        <TransferSpotDialog
          open={showTransferDialog}
          onOpenChange={setShowTransferDialog}
          signup={
            signups?.find((s) => s.id === transferGiver.id) ?? transferGiver
          }
          event={event}
          signups={signups ?? []}
          mode="member"
          transfer={signupActions.transfer}
        />
      )}

      <ConfirmDialog
        open={showCancelRsvpConfirm}
        onOpenChange={setShowCancelRsvpConfirm}
        title="Cancel RSVP"
        description={`Remove your signup from "${event.name}"?`}
        confirmLabel="Cancel RSVP"
        variant="destructive"
        onConfirm={async () => {
          if (!mySignup) return;
          try {
            await signupActions.cancel.mutateAsync({ id: mySignup.id });
            toast.success('RSVP cancelled');
          } catch {
            toast.error('Failed to cancel RSVP');
          }
        }}
      />

      <ConfirmDialog
        open={showReopenConfirm}
        onOpenChange={setShowReopenConfirm}
        title="Reopen Signups"
        description={`Reopen signups for "${event.name}" and allow new RSVPs? Existing confirmations will be kept and no announcement will be sent.`}
        confirmLabel="Reopen Signups"
        variant="warning"
        isLoading={actions.reopenSignups.isPending}
        onConfirm={async () => {
          try {
            await actions.reopenSignups.mutateAsync();
            toast.success('Signups reopened');
          } catch (err: unknown) {
            const message = extractApiError(err);
            toast.error(message || 'Failed to reopen signups');
          }
        }}
      />

      <SignupFeedbackDialog
        open={signupFeedback !== null && signupFeedback.eventId === event?.id}
        mode={signupFeedback?.mode ?? 'refused'}
        reasons={signupFeedback?.reasons ?? []}
        host={event?.host}
        onOpenChange={(next) => {
          if (!next) setSignupFeedback(null);
        }}
        onSignUpMaybe={() => {
          setSignupFeedback(null);
          void trySignup('tentative');
        }}
      />
      {event && (
        <EventSignupModal
          event={event}
          intent={signupModal.intent}
          profile={profile}
          steamAccountId={currentUser?.steam_account_id}
          steamAccountNotFound={currentUser?.steam_account_not_found}
          hasRegisteredSteamId={
            signupPrecheck.eligibility?.has_registered_steam_id
          }
          open={signupModal.open}
          onOpenChange={(open) => setSignupModal((s) => ({ ...s, open }))}
          onSignUpMaybe={() => {
            setSignupModal((s) => ({ ...s, open: false }));
            void trySignup('tentative');
          }}
        />
      )}
    </div>
  );
}
