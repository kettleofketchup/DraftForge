import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { FriendIdField } from '~/components/events/EventSignupModal/FriendIdField';
import { FriendIdInputSchema } from '~/components/events/EventSignupModal/schema';
import { FormDialog } from '~/components/ui/dialogs';
import { Form } from '~/components/ui/form';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { friendIdErrorMessage } from './errors';

const log = getLogger('signup-friend-id');

const FriendIdFormSchema = z.object({
  steam_account_id: FriendIdInputSchema.refine(
    (v) => v !== '',
    'Enter a Friend ID',
  ),
});

type FriendIdForm = z.infer<typeof FriendIdFormSchema>;

export interface FriendIdDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  gameType?: number;
  isSaving: boolean;
  /** Resolves on success; a rejection is mapped onto the field or a toast. */
  onSave: (steamAccountId: string) => Promise<unknown>;
  testId?: string;
}

export function FriendIdDialog({
  open,
  onOpenChange,
  title,
  description,
  gameType,
  isSaving,
  onSave,
  testId = 'friend-id-dialog',
}: FriendIdDialogProps) {
  const form = useForm<FriendIdForm>({
    resolver: zodResolver(FriendIdFormSchema),
    defaultValues: { steam_account_id: '' },
  });
  const { reset } = form;

  useEffect(() => {
    if (open) reset({ steam_account_id: '' });
  }, [open, reset]);

  const submit = form.handleSubmit(async ({ steam_account_id }) => {
    try {
      await onSave(steam_account_id);
      onOpenChange(false);
    } catch (err) {
      const fieldMessage = friendIdErrorMessage(err);
      if (fieldMessage) {
        form.setError('steam_account_id', { message: fieldMessage });
        return;
      }
      log.warn('Friend ID save failed', err);
      toast.error(extractApiError(err) ?? 'Failed to save the Friend ID');
    }
  });

  return (
    <FormDialog
      open={open}
      onOpenChange={(next) => {
        if (!next && isSaving) return;
        onOpenChange(next);
      }}
      title={title}
      description={description}
      submitLabel="Save"
      isSubmitting={isSaving}
      onSubmit={submit}
      size="sm"
      data-testid={testId}
      submitTestId={`${testId}-save`}
      cancelTestId={`${testId}-cancel`}
    >
      <Form {...form}>
        <FriendIdField
          control={form.control as never}
          gameType={gameType}
          testId={`${testId}-input`}
          placeholder="Steam Friend ID (number)"
        />
      </Form>
    </FormDialog>
  );
}
