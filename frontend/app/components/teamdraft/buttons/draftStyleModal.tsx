import { zodResolver } from '@hookform/resolvers/zod';
import { Settings } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { updateDraftOptions } from '~/components/api/tournamentAPI';
import { TEAMS_BUTTONS_WIDTH } from '~/components/constants';
import { DIALOG_CSS } from '~/components/reusable/modal';
import { Button } from '~/components/ui/button';
import { CancelButton, PrimaryButton } from '~/components/ui/buttons';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '~/components/ui/dialog';
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { Switch } from '~/components/ui/switch';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { useCanManageCurrentTournament } from '~/hooks/useCanManageTournament';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';

import { Label } from '~/components/ui/label';
import { hydrateTournament } from '~/lib/hydrateTournament';
import { getLogger } from '~/lib/logger';
import { updateDraftStyleHook } from '../hooks/updateDraftStyleHook';
import {
  DraftOptionsFormSchema,
  draftOptionsFormToPatch,
  draftOptionsToFormInput,
  type DraftOptionsFormInput,
  type DraftOptionsFormValues,
} from '../schemas';
import type { DraftType } from '../types';
const log = getLogger('DraftStyleModal');

const DraftOptionsSection: React.FC = () => {
  const tournament = useUserStore((state) => state.tournament);
  const draft = useUserStore((state) => state.draft);
  const setTournament = useUserStore((state) => state.setTournament);
  const setDraft = useUserStore((state) => state.setDraft);
  const options = tournament?.draft_options ?? draft?.draft_options;

  const form = useForm<DraftOptionsFormInput, unknown, DraftOptionsFormValues>({
    resolver: zodResolver(DraftOptionsFormSchema),
    defaultValues: draftOptionsToFormInput(options),
  });
  const { isDirty } = form.formState;

  useEffect(() => {
    if (!form.formState.isDirty) form.reset(draftOptionsToFormInput(options));
  }, [options]);

  const onSubmit = async (values: DraftOptionsFormValues) => {
    if (tournament.pk === null) return;
    const request = updateDraftOptions(
      tournament.pk,
      draftOptionsFormToPatch(values),
    );
    toast.promise(request, {
      loading: 'Saving draft timer settings...',
      success: 'Draft timer settings saved',
      error: 'Failed to save draft timer settings',
    });
    try {
      const data = await request;
      setTournament(
        hydrateTournament(
          data as typeof data & { _users?: Record<number, unknown> },
        ) as typeof data,
      );
      setDraft(data.draft as DraftType);
      form.reset(values);
    } catch (error) {
      log.error('Failed to save draft options', { error });
    }
  };

  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit(onSubmit)}
        className="space-y-4 rounded-lg border p-4"
        data-testid="draft-options-form"
      >
        <h3 className="text-lg font-semibold">Pick Timer</h3>
        <FormField
          control={form.control}
          name="timer_enabled"
          render={({ field }) => (
            <FormItem className="flex items-center justify-between">
              <FormLabel>Timer enabled</FormLabel>
              <FormControl>
                <Switch
                  checked={field.value}
                  onCheckedChange={field.onChange}
                  data-testid="draft-options-timer-enabled"
                />
              </FormControl>
            </FormItem>
          )}
        />
        <div className="grid grid-cols-2 gap-4">
          <FormField
            control={form.control}
            name="grace_time_s"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Grace time (s)</FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    step="1"
                    data-testid="draft-options-grace-s"
                    name={field.name}
                    ref={field.ref}
                    onBlur={field.onBlur}
                    value={field.value as string | number}
                    onChange={(e) => field.onChange(e.target.value)}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="reserve_time_s"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Reserve time (s)</FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    step="1"
                    data-testid="draft-options-reserve-s"
                    name={field.name}
                    ref={field.ref}
                    onBlur={field.onBlur}
                    value={field.value as string | number}
                    onChange={(e) => field.onChange(e.target.value)}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
        <PrimaryButton
          type="submit"
          disabled={!isDirty}
          data-testid="draft-options-save"
        >
          Save timer settings
        </PrimaryButton>
      </form>
    </Form>
  );
};

interface DraftStyleModalProps {
  /** Activity sessions can inspect stats but manage settings on the website. */
  readOnly?: boolean;
  /** External open state control (optional) */
  externalOpen?: boolean;
  /** External open state change handler (optional) */
  onExternalOpenChange?: (open: boolean) => void;
  /** Whether to show the trigger button (default: true) */
  showTrigger?: boolean;
}

export const DraftStyleModal: React.FC<DraftStyleModalProps> = ({
  externalOpen,
  onExternalOpenChange,
  showTrigger = true,
  readOnly = false,
}) => {
  const canManage = useCanManageCurrentTournament();
  const isStaff = () => !readOnly && canManage;
  const draft = useUserStore((state) => state.draft);

  const setDraft = useUserStore((state) => state.setDraft);
  const [internalOpen, setInternalOpen] = useState(false);

  // Use external open state if provided, otherwise use internal state
  const open = externalOpen !== undefined ? externalOpen : internalOpen;
  const setOpen = onExternalOpenChange || setInternalOpen;
  const [selectedStyle, setSelectedStyle] = useState<
    'snake' | 'normal' | 'shuffle'
  >(draft?.draft_style || 'snake');

  const draftPredictedMMRs = useTournamentStore(
    (state) => state.draftPredictedMMRs,
  );
  const updateDraftPredictedMMRs = useTournamentStore(
    (state) => state.updateDraftPredictedMMRs,
  );

  useEffect(() => {
    if (open && draft && draft.pk !== null) {
      updateDraftPredictedMMRs(draft.pk);
    }
  }, [open, draft]);

  useEffect(() => {}, [draftPredictedMMRs]);

  const handleStyleChange = async (
    newStyle: 'snake' | 'normal' | 'shuffle',
  ) => {
    if (!draft) return;

    try {
      // TODO: Add API call to update draft style
      // const updatedDraft = await updateDraftStyle(draft.pk, newStyle);

      // For now, update locally
      log.debug('Handling style change', { draft, newStyle });
      const updatedDraft: DraftType = {
        ...draft,
        pk: draft.pk,
        draft_style: newStyle as 'snake' | 'normal' | 'shuffle',
      };

      await updateDraftStyleHook({
        draftStyle: newStyle,
        draft: draft,
        setDraft: setDraft,
      });
      setDraft(updatedDraft);
      setSelectedStyle(newStyle);
      setOpen(false);
    } catch (error) {
      console.error('Failed to update draft style:', error);
    }
  };

  const formatMMR = (mmr: number) => {
    return mmr.toLocaleString();
  };

  const calculateBalance = (firstPick: number, lastPick: number) => {
    const diff = Math.abs(firstPick - lastPick);
    const avg = (firstPick + lastPick) / 2;
    const balancePercentage = avg > 0 ? (diff / avg) * 100 : 0;
    return balancePercentage.toFixed(1);
  };

  const dialogButton = () => {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <DialogTrigger asChild>
            <PrimaryButton
              color="blue"
              className={`w-[${TEAMS_BUTTONS_WIDTH}]`}
            >
              <Settings className="mr-2 h-4 w-4" />
              Draft Style
            </PrimaryButton>
          </DialogTrigger>
        </TooltipTrigger>
        <TooltipContent>
          <p>Configure draft style and view MMR balance</p>
        </TooltipContent>
      </Tooltip>
    );
  };

  // When using external control, we need to render the Dialog even if draft is null
  // so the open state works properly. Only skip render for trigger mode without draft.
  if (!draft && showTrigger) {
    return null;
  }

  const snakeBalance = () =>
    calculateBalance(
      draftPredictedMMRs.snake_first_pick_mmr || 0,
      draftPredictedMMRs.snake_last_pick_mmr || 0,
    );

  const normalBalance = () =>
    calculateBalance(
      draftPredictedMMRs.normal_first_pick_mmr || 0,
      draftPredictedMMRs.normal_last_pick_mmr || 0,
    );
  const getButtons = () => {
    // Non-staff can only view the balance stats, not change the draft style
    if (!isStaff()) return null;

    return (
      <Button
        onClick={() => handleStyleChange(selectedStyle)}
        disabled={selectedStyle === draft?.draft_style}
        data-testid={`apply-${selectedStyle}-draft-button`}
      >
        Apply{' '}
        {selectedStyle === 'snake'
          ? 'Snake'
          : selectedStyle === 'normal'
            ? 'Normal'
            : 'Shuffle'}{' '}
        Draft
      </Button>
    );
  };
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {showTrigger && dialogButton()}
      <DialogContent className={`${DIALOG_CSS} max-w-2xl`}>
        <DialogHeader>
          <DialogTitle>
            {isStaff() ? 'Draft Style Configuration' : 'Draft Balance Stats'}
          </DialogTitle>
          <DialogDescription>
            {isStaff()
              ? 'Choose draft style and compare team balance using MMR projections'
              : 'Compare team balance across different draft styles'}
          </DialogDescription>
        </DialogHeader>

        {!draft ? (
          <div className="py-8 text-center text-muted-foreground">
            <p className="font-medium">Draft not initialized</p>
            <p className="text-sm mt-2">
              Captains must be assigned before balance stats are available.
            </p>
          </div>
        ) : (
          <div className="space-y-6">
            {/* Draft Style Selection */}
            <div className="space-y-2">
              <Label className="text-sm font-medium">Draft Style</Label>
              <Select
                value={selectedStyle}
                onValueChange={(value) =>
                  setSelectedStyle(value as 'snake' | 'normal' | 'shuffle')
                }
              >
                <SelectTrigger className="w-full !h-auto py-3 !whitespace-normal [&_[data-slot=select-value]]:!line-clamp-none inset-ring inset-ring-primary/30 border-primary/20 hover:inset-ring-primary/50">
                  <SelectValue placeholder="Select draft style" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="snake" className="py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-medium">Snake Draft</span>
                      <span className="text-xs text-muted-foreground">
                        1st, 2nd, 3rd, 4th, 4th, 3rd, 2nd, 1st...
                      </span>
                    </div>
                  </SelectItem>
                  <SelectItem value="normal" className="py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-medium">Normal Draft</span>
                      <span className="text-xs text-muted-foreground">
                        1st, 2nd, 3rd, 4th, 1st, 2nd, 3rd, 4th...
                      </span>
                    </div>
                  </SelectItem>
                  <SelectItem value="shuffle" className="py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-medium">Shuffle Draft</span>
                      <span className="text-xs text-muted-foreground">
                        Lowest MMR team picks first, recalculated each round
                      </span>
                    </div>
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            {/* MMR Comparison */}
            <div className="space-y-4">
              <h3 className="text-lg font-semibold">Team Balance Comparison</h3>

              {/* Snake Draft Stats */}
              <div className="rounded-lg border p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <h4 className="font-medium text-draft-snake">Snake Draft</h4>
                  <span className="text-xs bg-draft-snake/15 text-draft-snake px-2 py-1 rounded">
                    {snakeBalance()}% imbalance
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-4 text-sm">
                  <div>
                    <span className="text-muted-foreground">
                      First Pick Team:{' '}
                    </span>
                    <span className="font-medium">
                      {formatMMR(draftPredictedMMRs.snake_first_pick_mmr || 0)}{' '}
                      MMR
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">
                      Last Pick Team:{' '}
                    </span>
                    <span className="font-medium">
                      {formatMMR(draftPredictedMMRs.snake_last_pick_mmr || 0)}{' '}
                      MMR
                    </span>
                  </div>
                </div>
                <div className="text-xs text-muted-foreground">
                  Difference:{' '}
                  {formatMMR(
                    Math.abs(
                      (draftPredictedMMRs.snake_first_pick_mmr || 0) -
                        (draftPredictedMMRs.snake_last_pick_mmr || 0),
                    ),
                  )}{' '}
                  MMR
                </div>
              </div>

              {/* Normal Draft Stats */}
              <div className="rounded-lg border p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <h4 className="font-medium text-draft-normal-ink">
                    Normal Draft
                  </h4>
                  <span className="text-xs bg-draft-normal/15 text-draft-normal-ink px-2 py-1 rounded">
                    {normalBalance()}% imbalance
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-4 text-sm">
                  <div>
                    <span className="text-muted-foreground">
                      First Pick Team:{' '}
                    </span>
                    <span className="font-medium">
                      {formatMMR(draftPredictedMMRs.normal_first_pick_mmr || 0)}{' '}
                      MMR
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">
                      Last Pick Team:{' '}
                    </span>
                    <span className="font-medium">
                      {formatMMR(draftPredictedMMRs.normal_last_pick_mmr || 0)}{' '}
                      MMR
                    </span>
                  </div>
                </div>
                <div className="text-xs text-muted-foreground">
                  Difference:{' '}
                  {formatMMR(
                    Math.abs(
                      (draftPredictedMMRs.normal_first_pick_mmr || 0) -
                        (draftPredictedMMRs.normal_last_pick_mmr || 0),
                    ),
                  )}{' '}
                  MMR
                </div>
              </div>

              {/* Shuffle Draft Stats */}
              <div className="rounded-lg border p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <h4 className="font-medium text-draft-shuffle-ink">
                    Shuffle Draft
                  </h4>
                  <span className="text-xs bg-draft-shuffle/15 text-draft-shuffle-ink px-2 py-1 rounded">
                    Dynamic balance
                  </span>
                </div>
                <p className="text-sm text-muted-foreground">
                  Pick order adjusts after each selection to favor the lowest
                  MMR team. Cannot predict final balance - depends on captain
                  choices.
                </p>
              </div>

              {/* Recommendation */}
              <div className="bg-info/10 rounded-lg p-3">
                <p className="text-sm text-info">
                  <strong>Recommendation:</strong>{' '}
                  {snakeBalance() < normalBalance() ? (
                    <>
                      Snake draft provides better balance ({snakeBalance()}% vs{' '}
                      {normalBalance()} % imbalance)
                    </>
                  ) : (
                    <>
                      Normal draft provides better balance ({normalBalance()}%
                      vs {snakeBalance()}% imbalance)
                    </>
                  )}
                </p>
              </div>
            </div>
          </div>
        )}

        {isStaff() && (
          <div className="mt-6">
            <DraftOptionsSection />
          </div>
        )}

        <DialogFooter className="gap-2">
          <DialogClose asChild>
            <CancelButton />
          </DialogClose>
          {draft && getButtons()}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};
