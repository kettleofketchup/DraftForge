import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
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
import { holdSeatFormSchema, type HoldSeatFormValues } from './seats';

/** Staff keep a seat on a roster for someone who has not signed up yet. */
export function HoldSeatDialog({
  open,
  onOpenChange,
  rosterName,
  submitting,
  onHold,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  rosterName: string;
  submitting: boolean;
  onHold: (values: HoldSeatFormValues) => Promise<boolean>;
}) {
  const form = useForm<HoldSeatFormValues>({
    resolver: zodResolver(holdSeatFormSchema),
    mode: 'onChange',
    defaultValues: { discord_id: '', note: '' },
  });
  const { reset } = form;
  useEffect(() => {
    reset({ discord_id: '', note: '' });
  }, [open, reset]);
  const valid = holdSeatFormSchema.safeParse(form.watch()).success;
  const submit = form.handleSubmit(async (values) => {
    if (await onHold(values)) onOpenChange(false);
  });

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Hold a seat on ${rosterName}`}
      description="The seat counts against the roster's capacity until you grant it or cancel the hold. Nobody is seated in it automatically, even when the person signs up."
      confirmLabel="Hold seat"
      isLoading={submitting}
      confirmDisabled={!valid || submitting}
      closeOnConfirm={false}
      onConfirm={() => submit()}
      contentTestId="hold-seat-dialog"
      confirmTestId="hold-seat-confirm"
      bodyContent={
        <Form {...form}>
          <div className="flex flex-col gap-4">
            <FormField
              control={form.control}
              name="note"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Held for (staff only)</FormLabel>
                  <FormControl>
                    <Input {...field} data-testid="hold-seat-note" />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="discord_id"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Discord user ID (optional)</FormLabel>
                  <FormControl>
                    <Input
                      {...field}
                      inputMode="numeric"
                      data-testid="hold-seat-discord-id"
                    />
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
