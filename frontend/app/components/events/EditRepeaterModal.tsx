import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import type { EventRepeaterType } from '~/components/api/api';
import {
  lobbyPasswordPayload,
  refineLobbyPassword,
} from '~/components/lobby/password';
import {
  DraftSettingsFormSchema,
  draftSettingsFormToEventFields,
  draftSettingsToFormInput,
  eventFieldsToDraftSettingsFormInput,
  shouldSendHeroDraftConfig,
  toDraftStyle,
} from '~/components/teamdraft/schemas';
import { useUpdateEventRepeaterMutation } from '~/hooks/useEvent';
import { useRepeaterLobbyPassword } from '~/hooks/useLobbyPassword';
import { ApprovalConfigSection } from './ApprovalConfigSection';
import {
  discordResetValues,
  dotaLobbyResetValues,
  EVENT_TEMPLATE_DEFAULTS,
  eventFieldTestIds,
  EventFormDialog,
  type EventFormDialogHandle,
  EventIdentityFields,
  EventLobbyFields,
  EventTournamentFields,
  readyCheckResetValues,
  SeriesScheduleFields,
  TimezoneField,
} from './form';
import { applyRosterTemplateErrors } from './form/applyRosterTemplateErrors';
import {
  applyServerFieldErrors,
  HERO_DRAFT_CONFIG_ERROR_PATHS,
} from './form/applyServerFieldErrors';
import { MembershipRequirementSection } from './MembershipRequirementSection';
import { ReadyCheckConfigSection } from './ReadyCheckConfigSection';
import {
  ROSTER_CONFIG_DEFAULTS,
  rosterConfigFrom,
  rosterConfigSchema,
  withDerivedMaxPlayers,
} from './rosterConfig';
import { RosterConfigSection } from './RosterConfigSection';
import {
  DISCORD_CONFIG_DEFAULTS,
  discordConfigSchema,
  DOTA_LOBBY_CONFIG_DEFAULTS,
  dotaLobbyConfigSchema,
  eventIdentitySchema,
  eventTemplateSchema,
  Frequency,
  READY_CHECK_CONFIG_DEFAULTS,
  readyCheckConfigSchema,
  refineMembership,
  refineReadyCheck,
  refineSignupWindow,
  SIGNUP_OPEN_DEFAULTS,
  SIGNUP_WINDOW_DEFAULTS,
  signupOpenSchema,
  signupWindowSchema,
} from './schemas';
import { ScopedDiscordConfigSection as DiscordConfigSection } from './ScopedDiscordConfigSection';
import { signupLineFrom } from './signupLine';
import { SignupLineConfigSection } from './SignupLineConfigSection';
import { signupOpenFrom } from './signupOpen';
import {
  SERIES_IMMEDIATE_HELP,
  SERIES_POLICY_CHANGE_HELP,
  SignupOpenSection,
} from './SignupOpenSection';
import { signupRulesFrom } from './signupRules';
import { SignupRulesSection } from './SignupRulesSection';
import { signupWindowFrom } from './signupWindow';
import { SignupWindowSection } from './SignupWindowSection';

const editRepeaterSchema = eventIdentitySchema
  .merge(eventTemplateSchema)
  .extend({
    frequency: z.string(),
    day_of_week: z.number().int().min(0).max(6).optional(),
    time_of_day: z.string(),
    ends_at: z.string().optional(),
    generate_days_ahead: z.number().int().min(1),
    discord_notify_new_events: z.boolean(),
  })
  .merge(discordConfigSchema)
  .merge(dotaLobbyConfigSchema)
  .merge(DraftSettingsFormSchema)
  .merge(readyCheckConfigSchema)
  .merge(signupOpenSchema)
  .merge(signupWindowSchema)
  .merge(rosterConfigSchema)
  .superRefine((values, ctx) => {
    refineLobbyPassword(values, ctx);
    refineSignupWindow(values, ctx);
  });

const ids = eventFieldTestIds('edit-series');

type EditRepeaterInput = z.infer<typeof editRepeaterSchema>;

interface EditRepeaterModalProps {
  repeater: EventRepeaterType | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function EditRepeaterModal({
  repeater,
  open,
  onOpenChange,
}: EditRepeaterModalProps) {
  const [isSubmitting, setIsSubmitting] = useState(false);
  const mutation = useUpdateEventRepeaterMutation(repeater?.id ?? 0);
  const { data: savedPassword } = useRepeaterLobbyPassword(repeater?.id, open);
  const tabs = useRef<EventFormDialogHandle>(null);
  // The series the form was filled from: a refetch keeps it, so it can't discard edits.
  const [filledFrom, setFilledFrom] = useState<EventRepeaterType | null>(null);
  if (!open && filledFrom) setFilledFrom(null);
  if (open && repeater && repeater.id !== filledFrom?.id)
    setFilledFrom(repeater);
  const schema = useMemo(
    () =>
      editRepeaterSchema
        .superRefine(refineMembership)
        .superRefine((values, ctx) =>
          refineReadyCheck(values, ctx, {
            baseline: readyCheckResetValues(filledFrom),
          }),
        ),
    [filledFrom],
  );

  // 3-generic useForm to align TFieldValues=z.input and TTransformedValues=z.output
  // — zodResolver returns Resolver<z.input<S>, _, z.output<S>> under zod 4.
  // See https://github.com/react-hook-form/resolvers/issues/792.
  const form = useForm<
    z.input<typeof editRepeaterSchema>,
    unknown,
    EditRepeaterInput
  >({
    resolver: zodResolver(schema),
    defaultValues: {
      ...EVENT_TEMPLATE_DEFAULTS,
      frequency: Frequency.WEEKLY,
      day_of_week: undefined,
      time_of_day: '19:00',
      ends_at: '',
      generate_days_ahead: 7,
      timezone: '',
      discord_notify_new_events: true,
      ...DISCORD_CONFIG_DEFAULTS,
      ...DOTA_LOBBY_CONFIG_DEFAULTS,
      ...READY_CHECK_CONFIG_DEFAULTS,
      ...draftSettingsToFormInput(null),
      ...SIGNUP_OPEN_DEFAULTS,
      ...SIGNUP_WINDOW_DEFAULTS,
      ...ROSTER_CONFIG_DEFAULTS,
    },
  });

  useEffect(() => {
    if (repeater && open) {
      form.reset({
        name: repeater.name,
        description: repeater.description,
        tournament_name: repeater.tournament_name,
        tournament_type: repeater.tournament_type,
        game_type: repeater.game_type,
        draft_type: toDraftStyle(repeater.draft_type),
        ...eventFieldsToDraftSettingsFormInput(repeater),
        game_mode: repeater.game_mode,
        custom_game_name: repeater.custom_game_name,
        captains_draft_time: repeater.captains_draft_time,
        lobby_steam_league_id: repeater.lobby_steam_league_id,
        people_per_team: repeater.people_per_team,
        number_of_teams: repeater.number_of_teams,
        frequency: repeater.frequency,
        day_of_week: repeater.day_of_week ?? undefined,
        time_of_day: repeater.time_of_day?.slice(0, 5) ?? '19:00',
        ends_at: repeater.ends_at ?? '',
        generate_days_ahead: repeater.generate_days_ahead,
        timezone: repeater.timezone,
        discord_notify_new_events: repeater.discord_notify_new_events,
        ...discordResetValues(repeater),
        ...signupRulesFrom(repeater),
        ...signupLineFrom(repeater),
        ...rosterConfigFrom(repeater),
        ...signupOpenFrom(repeater),
        ...signupWindowFrom(repeater),
        ...dotaLobbyResetValues(repeater, { savedFromMode: true }),
        ...readyCheckResetValues(repeater),
      });
    }
  }, [filledFrom]);

  // The fixed password is write-only on the series: prefill it from the
  // staff-only endpoint unless staff already typed one. Runs after the reset
  // above, so a reset never leaves it empty. Left empty (the endpoint failed
  // or is still loading), the saved password is kept.
  useEffect(() => {
    if (
      open &&
      savedPassword?.mode === 'fixed' &&
      !form.getFieldState('dota_lobby_password').isDirty
    ) {
      form.setValue('dota_lobby_password', savedPassword.password ?? '');
    }
  }, [savedPassword, filledFrom, open]);

  async function onSubmit(data: EditRepeaterInput) {
    if (isSubmitting || !repeater) return;
    setIsSubmitting(true);
    try {
      const {
        dota_lobby_password_mode,
        dota_lobby_password,
        dota_lobby_password_saved,
        draft_timer_enabled,
        draft_grace_time_s,
        draft_reserve_time_s,
        draft_timeout_action,
        hero_timer_enabled,
        hero_grace_time_s,
        hero_reserve_time_s,
        hero_draft_config,
        ...rest
      } = data;
      await mutation.mutateAsync({
        ...withDerivedMaxPlayers(rest),
        ...draftSettingsFormToEventFields(
          {
            draft_timer_enabled,
            draft_grace_time_s,
            draft_reserve_time_s,
            draft_timeout_action,
            hero_timer_enabled,
            hero_grace_time_s,
            hero_reserve_time_s,
            hero_draft_config,
          },
          {
            includeHeroDraftConfig: shouldSendHeroDraftConfig(
              'edit',
              form,
              false,
            ),
          },
        ),
        ...lobbyPasswordPayload({
          game_type: data.game_type,
          dota_lobby_password_mode,
          dota_lobby_password,
          dota_lobby_password_saved,
        }),
        day_of_week: data.day_of_week ?? null,
        ends_at: data.ends_at || null,
      });
      toast.success('Series updated — upcoming events have been synced');
      onOpenChange(false);
    } catch (error) {
      if (applyServerFieldErrors(form, error, HERO_DRAFT_CONFIG_ERROR_PATHS)) {
        tabs.current?.selectTab('tournament');
      } else if (applyRosterTemplateErrors(form, error)) {
        tabs.current?.selectTab('rosters');
      }
      toast.error('Failed to update repeating event');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <EventFormDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Edit Repeating Event"
      description="Changes apply to future generated events only."
      submitLabel="Save"
      form={form}
      onValid={onSubmit}
      isSubmitting={isSubmitting}
      tabTestIdPrefix="edit-series"
      tabRef={tabs}
      data-testid="edit-series-modal"
      tabs={[
        {
          value: 'event',
          content: (
            <>
              <EventIdentityFields control={form.control} testIds={ids} />
              <SeriesScheduleFields
                control={form.control}
                testIdPrefix="edit-series"
                showStartsAt={false}
              />
              <TimezoneField
                control={form.control}
                triggerTestId={ids.timezone}
              />
              <SignupOpenSection
                control={form.control}
                helpText={`${SERIES_POLICY_CHANGE_HELP} ${SERIES_IMMEDIATE_HELP}`}
              />
              <SignupWindowSection control={form.control} preview="series" />
              <SignupLineConfigSection control={form.control} />
            </>
          ),
        },
        {
          value: 'tournament',
          content: (
            <EventTournamentFields
              control={form.control}
              testIds={ids}
              heroDraft={{ status: repeater?.hero_draft_config_status }}
            />
          ),
        },
        {
          value: 'lobby',
          content: (
            <EventLobbyFields
              control={form.control}
              scope="series"
              saved={savedPassword}
            />
          ),
        },
        {
          value: 'approval',
          content: (
            <div className="space-y-6">
              <ApprovalConfigSection control={form.control} />
              <SignupRulesSection control={form.control} />
              <MembershipRequirementSection
                control={form.control}
                organizationId={repeater?.organization ?? 0}
              />
            </div>
          ),
        },
        {
          value: 'rosters',
          content: (
            <RosterConfigSection
              control={form.control}
              organizationId={repeater?.organization ?? 0}
              syncNote="series"
            />
          ),
        },
        {
          value: 'discord',
          lazy: true,
          content: (
            <DiscordConfigSection
              control={form.control}
              isRepeater={true}
              organizationId={repeater?.organization ?? 0}
              previewContext={
                repeater
                  ? { type: 'repeater', repeaterId: repeater.id }
                  : undefined
              }
            />
          ),
        },
        {
          value: 'ready',
          content: (
            <ReadyCheckConfigSection
              control={form.control}
              setValue={form.setValue}
              organizationId={repeater?.organization ?? null}
            />
          ),
        },
      ]}
    />
  );
}
