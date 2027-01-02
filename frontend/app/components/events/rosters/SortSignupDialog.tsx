import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useMemo } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { getOverrideRequired } from '~/components/api/overridesAPI';
import type {
  EventRosterOut,
  GateSpec,
} from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import { isOverrideCancelled } from '~/components/events/useOverridePromise';
import type { PlaceSignup } from '~/components/events/usePlaceSignup';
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
import { Switch } from '~/components/ui/switch';
import { DisplayName } from '~/components/user/avatar';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { sortSignupSchemaFor, type SortSignupFormValues } from './seats';
import { useStaffRosterSeats } from './useRosterSeats';

const log = getLogger('events.staffPlacement');

const EMPTY: SortSignupFormValues = {
  roster_key: '',
  force_main: false,
  reason: '',
};

function gateRange(gate: GateSpec | undefined): string | null {
  if (!gate) return null;
  const fmt = (n: number) => n.toLocaleString('en-US');
  const unit = gate.unit ? ` ${gate.unit}` : '';
  if (gate.min != null && gate.max != null)
    return `${fmt(gate.min)}–${fmt(gate.max)}${unit}`;
  if (gate.max != null) return `up to ${fmt(gate.max)}${unit}`;
  if (gate.min != null) return `${fmt(gate.min)}+${unit}`;
  return null;
}

function seatsText(open: number | null, capacity: number | null): string {
  if (open == null || capacity == null) return 'No seat limit';
  if (open === 0) return `Full (${capacity} of ${capacity})`;
  return `${open} of ${capacity} open`;
}

/** Staff sort a held Waitlist member onto a roster (RS-23), optionally over capacity. */
export function SortSignupDialog({
  signup,
  name,
  rosters,
  open,
  onOpenChange,
  place,
  reasonMode,
}: {
  signup: EventSignupType;
  name?: string;
  rosters: EventRosterOut[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  place: PlaceSignup['place'];
  reasonMode: 'required' | 'optional';
}) {
  const who = name ?? DisplayName(signup);
  const schema = useMemo(
    () => sortSignupSchemaFor(reasonMode === 'required'),
    [reasonMode],
  );
  const form = useForm<SortSignupFormValues>({
    resolver: zodResolver(schema),
    mode: 'onChange',
    defaultValues: EMPTY,
  });
  const { reset } = form;
  useEffect(() => {
    if (open) reset(EMPTY);
  }, [open, signup.id, reset]);

  const seats = useStaffRosterSeats(signup.event, open);
  const seatsByKey = useMemo(
    () => new Map((seats.data?.rosters ?? []).map((r) => [r.key, r])),
    [seats.data],
  );

  const values = form.watch();
  const chosen = rosters.find((r) => r.key === values.roster_key);
  const full = seatsByKey.get(values.roster_key)?.open_seats === 0;
  const valid = schema.safeParse(values).success;
  const submitting = form.formState.isSubmitting;

  const submit = form.handleSubmit(async (v) => {
    const forceMain = full && v.force_main;
    const reason = v.reason.trim() || undefined;
    try {
      const row = await place(
        { id: signup.id, name: who },
        { roster_key: v.roster_key, list: 'main', force_main: forceMain },
        reason,
      );
      const landed =
        rosters.find((r) => r.id === row.roster)?.name ?? chosen?.name ?? '';
      log.info('Signup sorted', {
        signupId: signup.id,
        rosterKey: v.roster_key,
        placement: row.placement,
        forceMain,
      });
      toast.success(
        row.placement === 'main'
          ? `${who} seated on ${landed}`
          : `${who} added to ${landed}'s Waitlist`,
      );
      onOpenChange(false);
    } catch (error) {
      if (isOverrideCancelled(error)) {
        log.info('Sort cancelled', { signupId: signup.id });
        return;
      }
      log.warn('Sort failed', {
        signupId: signup.id,
        rosterKey: v.roster_key,
        codes: getOverrideRequired(error)?.violations.map((x) => x.code),
      });
      toast.error(extractApiError(error) ?? `Could not sort ${who}`);
    }
  });

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Sort ${who} onto a roster`}
      description="Seat them on the roster you pick. If it is full, they join that roster's Waitlist in sign-up order unless you seat them over capacity."
      confirmLabel="Place"
      isLoading={submitting}
      confirmDisabled={!valid || submitting}
      closeOnConfirm={false}
      onConfirm={() => submit()}
      contentTestId="sort-signup-dialog"
      confirmTestId="sort-confirm"
      bodyContent={
        <Form {...form}>
          <div className="flex flex-col gap-4">
            <FormField
              control={form.control}
              name="roster_key"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Roster</FormLabel>
                  <FormControl>
                    <RadioGroup
                      value={field.value}
                      onValueChange={field.onChange}
                    >
                      {rosters.map((roster) => {
                        const view = seatsByKey.get(roster.key);
                        const range = gateRange(roster.gates[0]);
                        return (
                          <div
                            key={roster.key}
                            className="flex items-center gap-2"
                          >
                            <RadioGroupItem
                              value={roster.key}
                              id={`sort-roster-${roster.key}`}
                              data-testid={`sort-roster-option-${roster.key}`}
                              aria-label={roster.name}
                            />
                            <Label
                              htmlFor={`sort-roster-${roster.key}`}
                              className="flex flex-1 flex-wrap items-baseline gap-x-3 font-normal"
                            >
                              <span className="font-medium">{roster.name}</span>
                              {range && (
                                <span className="text-muted-foreground">
                                  {range}
                                </span>
                              )}
                              <span
                                className="ml-auto text-muted-foreground"
                                data-testid={`sort-roster-open-${roster.key}`}
                              >
                                {view
                                  ? seatsText(
                                      view.open_seats,
                                      view.general_capacity,
                                    )
                                  : seats.isError
                                    ? 'Seats unavailable'
                                    : '…'}
                              </span>
                            </Label>
                          </div>
                        );
                      })}
                    </RadioGroup>
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            {full && chosen && (
              <FormField
                control={form.control}
                name="force_main"
                render={({ field }) => (
                  <FormItem>
                    <div className="flex items-center gap-2">
                      <FormControl>
                        <Switch
                          checked={field.value}
                          onCheckedChange={field.onChange}
                          data-testid="sort-force-main"
                        />
                      </FormControl>
                      <FormLabel>Seat over capacity</FormLabel>
                    </div>
                    {!field.value && (
                      <p className="text-sm text-muted-foreground">
                        {`${chosen.name} is full. Without this, ${who} joins ${chosen.name}'s Waitlist in sign-up order.`}
                      </p>
                    )}
                  </FormItem>
                )}
              />
            )}
            <FormField
              control={form.control}
              name="reason"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>
                    {reasonMode === 'required'
                      ? 'Reason (required, recorded in signup history)'
                      : 'Reason (optional, recorded in signup history)'}
                  </FormLabel>
                  <FormControl>
                    <Input {...field} data-testid="sort-reason" />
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
