import { useCallback, useMemo } from 'react';

import {
  OVERRIDE_REASON_MAX_LENGTH,
  type OverrideAcknowledgement,
} from '~/components/api/overridesAPI';
import { getLogger } from '~/lib/logger';
import {
  useOverrideRetry,
  type OverrideDialogBinding,
} from './useOverrideRetry';

const log = getLogger('events.overridePromise');

export const OVERRIDE_CANCELLED = 'The override was cancelled.';

export class OverrideCancelledError extends Error {
  constructor(message: string = OVERRIDE_CANCELLED) {
    super(message);
    this.name = 'OverrideCancelledError';
  }
}

export function isOverrideCancelled(e: unknown): e is OverrideCancelledError {
  return e instanceof OverrideCancelledError;
}

export type OverridePromiseDialogProps = OverrideDialogBinding & {
  defaultReason: string;
  subject?: string;
};

export interface OverridePromise<Vars, Result> {
  /** Resolves after any override confirmation; rejects with OverrideCancelledError on cancel. */
  run: (vars: Vars, defaultReason?: string) => Promise<Result>;
  dialogProps: OverridePromiseDialogProps;
}

type Pending<Vars, Result> = {
  vars: Vars;
  reason?: string;
  resolve: (result: Result) => void;
  reject: (err: unknown) => void;
};

function prefill(reason: string | undefined): string {
  return reason && reason.length <= OVERRIDE_REASON_MAX_LENGTH ? reason : '';
}

/** Promise wrapper over useOverrideRetry: one call per action, settled after the dialog. */
export function useOverridePromise<Vars, Result>(
  send: (vars: Vars & OverrideAcknowledgement) => Promise<Result>,
  subjectOf: (vars: Vars) => string,
  opts: { cancelledMessage?: string } = {},
): OverridePromise<Vars, Result> {
  const { cancelledMessage } = opts;

  const action = useCallback(
    (ack: OverrideAcknowledgement, ctx: Pending<Vars, Result>) => {
      const reason = ack.reason ?? ctx.reason;
      return send({
        ...ctx.vars,
        acknowledged_codes: ack.acknowledged_codes,
        ...(reason ? { reason } : {}),
      });
    },
    [send],
  );

  const {
    run: retry,
    dialogProps,
    context,
  } = useOverrideRetry(action, {
    onSuccess: (result, ctx) => ctx.resolve(result),
    onError: (err, ctx) => ctx.reject(err),
  });

  const run = useCallback(
    (vars: Vars, defaultReason?: string) =>
      new Promise<Result>((resolve, reject) => {
        void retry({
          vars,
          ...(defaultReason ? { reason: defaultReason } : {}),
          resolve,
          reject,
        });
      }),
    [retry],
  );

  const { onOpenChange, submitting, override } = dialogProps;
  const closeDialog = useCallback(
    (open: boolean) => {
      // The confirmed request may still land; let it settle.
      if (!open && submitting) return;
      if (!open && context) {
        log.info('Override cancelled', {
          codes: override?.violations.map((v) => v.code) ?? [],
        });
        context.reject(new OverrideCancelledError(cancelledMessage));
      }
      onOpenChange(open);
    },
    [cancelledMessage, context, onOpenChange, override, submitting],
  );

  return useMemo(
    () => ({
      run,
      dialogProps: {
        ...dialogProps,
        onOpenChange: closeDialog,
        defaultReason: prefill(context?.reason),
        subject: context ? subjectOf(context.vars) : undefined,
      },
    }),
    [run, dialogProps, closeDialog, context, subjectOf],
  );
}
