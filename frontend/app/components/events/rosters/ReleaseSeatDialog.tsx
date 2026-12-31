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
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import {
  releaseSeatFormSchema,
  seatName,
  type ReleaseSeatFormValues,
  type SeatLike,
} from './seats';

const DESTINATIONS: { value: ReleaseSeatFormValues['to']; label: string }[] = [
  {
    value: 'fill',
    label:
      'Back in line: they keep their sign-up time and take an open seat if the line reaches them',
  },
  { value: 'none', label: 'Remove them from the event' },
];

/** Staff empty a special seat; the seat itself stays. */
export function ReleaseSeatDialog({
  open,
  onOpenChange,
  seat,
  occupantName,
  submitting,
  onRelease,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  seat: SeatLike | null;
  occupantName: string;
  submitting: boolean;
  onRelease: (values: ReleaseSeatFormValues) => Promise<boolean>;
}) {
  const form = useForm<ReleaseSeatFormValues>({
    resolver: zodResolver(releaseSeatFormSchema),
    mode: 'onChange',
    defaultValues: { to: 'fill', reason: '' },
  });
  const { reset } = form;
  useEffect(() => {
    reset({ to: 'fill', reason: '' });
  }, [open, seat?.id, reset]);
  const valid = releaseSeatFormSchema.safeParse(form.watch()).success;
  const submit = form.handleSubmit(async (values) => {
    if (await onRelease(values)) onOpenChange(false);
  });

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={seat ? `Release ${seatName(seat)} seat` : 'Release seat'}
      description={`${occupantName} leaves the seat. It stays reserved for staff to grant again.`}
      confirmLabel="Release seat"
      variant="destructive"
      isLoading={submitting}
      confirmDisabled={!valid || submitting}
      closeOnConfirm={false}
      onConfirm={() => submit()}
      contentTestId="release-seat-dialog"
      confirmTestId="release-seat-confirm"
      bodyContent={
        <Form {...form}>
          <div className="flex flex-col gap-4">
            <FormField
              control={form.control}
              name="to"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Where they go</FormLabel>
                  <FormControl>
                    <RadioGroup
                      value={field.value}
                      onValueChange={field.onChange}
                      className="gap-3"
                    >
                      {DESTINATIONS.map(({ value, label }) => (
                        <div key={value} className="flex items-start gap-2">
                          <RadioGroupItem
                            value={value}
                            id={`release-seat-to-${value}`}
                            data-testid={`release-seat-to-${value}`}
                          />
                          <Label
                            htmlFor={`release-seat-to-${value}`}
                            className="font-normal leading-snug"
                          >
                            {label}
                          </Label>
                        </div>
                      ))}
                    </RadioGroup>
                  </FormControl>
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
                    <Input {...field} data-testid="release-seat-reason" />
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
