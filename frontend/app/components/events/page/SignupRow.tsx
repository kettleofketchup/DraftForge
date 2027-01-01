import type { ReactNode } from 'react';

import {
  historySubjectFor,
  SignupHistoryButton,
} from '~/components/events/SignupHistorySheet';
import type { EventSignupType } from '~/components/events/schemas';
import { signupRowMmr } from '~/components/events/signupRowMmr';
import {
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import type { DotaProfileData } from '~/components/user';
import { UserEventStrip } from '~/components/user';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { useContextGameType } from '~/hooks/useGameType';
import { cn } from '~/lib/utils';

import { ROW_BADGES, type SignupRowAction } from './signupRowActions';

function ActionButton({
  action,
  signupId,
}: {
  action: SignupRowAction;
  signupId: number;
}) {
  const Icon = action.icon;
  const content = (
    <>
      <Icon className="h-3.5 w-3.5" aria-hidden />
      <span className="hidden lg:inline ml-1">{action.label}</span>
    </>
  );
  const common = {
    size: 'sm' as const,
    'data-testid': action.testId,
    'aria-label': action.ariaLabel,
    disabled: action.disabled,
    onClick: action.hint ? undefined : action.run,
  };
  const button =
    action.variant === 'destructive' ? (
      <DestructiveButton {...common} loading={action.loading}>
        {content}
      </DestructiveButton>
    ) : action.variant === 'primary' ? (
      <PrimaryButton {...common}>{content}</PrimaryButton>
    ) : (
      <SecondaryButton {...common} color={action.color}>
        {content}
      </SecondaryButton>
    );
  if (action.hint) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            tabIndex={0}
            className="inline-flex"
            data-testid={
              action.id === 'approve'
                ? `approve-held-hint-${signupId}`
                : undefined
            }
          >
            {button}
          </span>
        </TooltipTrigger>
        <TooltipContent>{action.hint}</TooltipContent>
      </Tooltip>
    );
  }
  return (
    <Tooltip>
      <TooltipTrigger asChild>{button}</TooltipTrigger>
      <TooltipContent
        className={action.tooltipAlways ? undefined : 'lg:hidden'}
      >
        {action.tooltip ?? action.label}
      </TooltipContent>
    </Tooltip>
  );
}

function stripProfileFor(
  signup: EventSignupType,
  user: UserType,
  orgId: number | undefined,
  gameType: ReturnType<typeof useContextGameType>,
): DotaProfileData | null {
  const baseProfile = signup.dota_profile as DotaProfileData | null;
  const orgMmr = signupRowMmr(user, signup, orgId, gameType);
  if (baseProfile) return { ...baseProfile, mmr: orgMmr };
  if (orgMmr == null) return null;
  return {
    positions: {
      pos_1: false,
      pos_2: false,
      pos_3: false,
      pos_4: false,
      pos_5: false,
    },
    rank_status: 'never',
    rank_medal: null,
    mmr: orgMmr,
    rank_screenshot: null,
    battlecup_screenshot: null,
    battle_cup_tier: null,
  } as DotaProfileData;
}

/** One signup as a strip: status badges, then staff actions from descriptors. */
export function SignupRow({
  signup,
  user,
  actions,
  status,
  orgId,
}: {
  signup: EventSignupType;
  user?: UserType;
  actions: SignupRowAction[];
  status: ReactNode;
  orgId?: number;
}) {
  const gameType = useContextGameType();
  const friendId = actions.find((a) => a.id === 'friend-id');
  const inline = actions.filter((a) => a.id !== 'friend-id');

  const statusSlot = (
    <div
      className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1"
      data-testid={`event-signup-status-${signup.id}`}
    >
      {status}
      {friendId && (
        <SecondaryButton
          size="sm"
          data-testid={friendId.testId}
          onClick={friendId.run}
        >
          <friendId.icon className="size-3.5" aria-hidden />
          {friendId.label}
        </SecondaryButton>
      )}
    </div>
  );

  const actionSlot = inline.length ? (
    <div className="flex gap-1 [&_button]:min-h-11 sm:[&_button]:min-h-8">
      {inline.map((action) =>
        action.id === 'history' ? (
          <SignupHistoryButton
            key={action.id}
            user={historySubjectFor(signup, user)}
            onClick={action.run}
          />
        ) : (
          <ActionButton key={action.id} action={action} signupId={signup.id} />
        ),
      )}
    </div>
  ) : undefined;

  if (user) {
    return (
      <UserEventStrip
        data-testid={`event-signup-row-${signup.id}`}
        className={ROW_BADGES}
        user={user}
        dotaProfile={stripProfileFor(signup, user, orgId, gameType)}
        selfReportedRank={signup.self_reported_rank}
        contextSlot={statusSlot}
        actionSlot={actionSlot}
      />
    );
  }

  return (
    <div
      className={cn(
        'flex items-center gap-3 rounded-lg p-2 border border-border/50 bg-muted/25',
        ROW_BADGES,
      )}
    >
      <div className="w-9 h-9 rounded-full bg-muted shrink-0 flex items-center justify-center text-xs text-muted-foreground">
        {(signup.username ?? '?')[0]?.toUpperCase()}
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium truncate">{DisplayName(signup)}</p>
      </div>
      {statusSlot}
      {actionSlot}
    </div>
  );
}
