import { useCallback } from 'react';
import { toast } from 'sonner';

import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import {
  useOverrideRetry,
  type OverrideDialogBinding,
} from './useOverrideRetry';

const log = getLogger('events.void');

type SignupOverrideContext = {
  id: number;
  name?: string;
  reason?: string;
  recipientUserId?: number;
};

const FAILURE = {
  void: 'Failed to void withdrawal',
  transfer: 'Failed to transfer place',
};

function subjectFor(ctx: SignupOverrideContext): string | undefined {
  if (!ctx.name) return undefined;
  return ctx.recipientUserId === undefined
    ? `voiding ${ctx.name}'s withdrawal`
    : `transferring ${ctx.name}'s place`;
}

type Send = (reason?: string) => Promise<void>;

/** Void withdrawal and staff spot transfer with the capacity override retry; Restore never overrides. */
export interface SignupOverride {
  fire: (id: number, name?: string) => Send;
  fireTransfer: (id: number, name: string, recipientUserId: number) => Send;
  dialogProps: OverrideDialogBinding & {
    defaultReason: string;
    subject?: string;
  };
}

export function useSignupOverride(
  signupActions: ReturnType<typeof useSignupActionMutations>,
): SignupOverride {
  const voidWithdrawal = signupActions.voidWithdrawal.mutateAsync;
  const transfer = signupActions.transfer.mutateAsync;

  const action = useCallback(
    (
      ack: OverrideAcknowledgement,
      ctx: SignupOverrideContext,
    ): Promise<unknown> => {
      const reason = ack.reason ?? ctx.reason;
      const vars = {
        id: ctx.id,
        ...(reason ? { reason } : {}),
        ...(ack.acknowledged_codes.length
          ? { acknowledged_codes: ack.acknowledged_codes }
          : {}),
      };
      return ctx.recipientUserId === undefined
        ? voidWithdrawal(vars)
        : transfer({ ...vars, recipient_user_id: ctx.recipientUserId });
    },
    [voidWithdrawal, transfer],
  );

  const { run, dialogProps, context } = useOverrideRetry(action, {
    rethrow: true,
    onError: (error, ctx) => {
      const kind = ctx.recipientUserId === undefined ? 'void' : 'transfer';
      log.warn('Signup override retry failed', {
        kind,
        signupId: ctx.id,
        error: extractApiError(error),
      });
      toast.error(extractApiError(error) ?? FAILURE[kind]);
    },
  });

  const fire = useCallback(
    (id: number, name?: string): Send =>
      async (reason) => {
        await run({
          id,
          ...(name ? { name } : {}),
          ...(reason ? { reason } : {}),
        });
      },
    [run],
  );

  const fireTransfer = useCallback(
    (id: number, name: string, recipientUserId: number): Send =>
      async (reason) => {
        await run({
          id,
          recipientUserId,
          ...(name ? { name } : {}),
          ...(reason ? { reason } : {}),
        });
      },
    [run],
  );

  return {
    fire,
    fireTransfer,
    dialogProps: {
      ...dialogProps,
      defaultReason: context?.reason ?? '',
      subject: context ? subjectFor(context) : undefined,
    },
  };
}
