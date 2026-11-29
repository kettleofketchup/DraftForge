import type { TFunction } from 'i18next';
import { useFormContext } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import {
  DiscordPreviewButton,
  type DiscordPreviewRenderControls,
} from '~/components/discord';
import { openSignupsFromForm } from '~/components/events/createEventPayload';
import {
  useEventFormNavigation,
  type EventFormNavigation,
} from '~/components/events/form/EventFormNavigation';
import { WEEKDAY_FREQUENCIES } from '~/components/events/schemas';
import { useUserStore } from '~/store/userStore';
import { previewEventDiscordMessage } from './api';
import {
  toApiContext,
  valuesModeFor,
  type DiscordPreviewContext,
} from './context';
import { EventPreviewBody, type MissingFieldAction } from './EventPreviewBody';
import { eventDiscordPreviewKeys } from './queryKeys';
import type { PreviewKind } from './schemas';
import { toPreviewValues } from './toPreviewValues';

export function kindTitle(
  t: TFunction<'discordPreview'>,
): Record<PreviewKind, () => string> {
  return {
    scheduled_event: () => t('kind.scheduled_event'),
    scheduled_event_sync: () => t('kind.scheduled_event_sync'),
    signup_reminder: () => t('kind.signup_reminder'),
    profile_reminder: () => t('kind.profile_reminder'),
    attendance_reminder: () => t('kind.attendance_reminder'),
    start_mention: () => t('kind.start_mention'),
    signup_post: () => t('kind.signup_post'),
    announcement_notice: () => t('kind.announcement_notice'),
    new_event_post: () => t('kind.new_event_post'),
  };
}

type FormValues = Record<string, unknown>;

const isEmpty = (value: unknown) =>
  value === undefined || value === null || value === '';

/** The first empty schedule control in visual order, else Frequency. */
function scheduleTarget(
  values: FormValues,
  { startsAtRendered }: { startsAtRendered: boolean },
): string {
  const { frequency } = values;
  if (isEmpty(frequency)) return 'frequency';
  if (
    WEEKDAY_FREQUENCIES.includes(frequency as string) &&
    isEmpty(values.day_of_week)
  ) {
    return 'day_of_week';
  }
  if (isEmpty(values.time_of_day)) return 'time_of_day';
  if (startsAtRendered && isEmpty(values.starts_at)) return 'starts_at';
  return 'frequency';
}

type DestinationFor = (
  values: FormValues,
  context: DiscordPreviewContext,
) => string;

const MISSING_FIELD_DESTINATIONS: ReadonlyMap<string, DestinationFor> = new Map<
  string,
  DestinationFor
>([
  ['name', () => 'name'],
  ['scheduled_at', () => 'scheduled_at'],
  [
    'schedule',
    (values, context) =>
      scheduleTarget(values, {
        startsAtRendered: valuesModeFor(context).creating,
      }),
  ],
]);

function missingFieldActions(
  navigation: EventFormNavigation,
  controls: DiscordPreviewRenderControls,
  getValues: () => FormValues,
  context: DiscordPreviewContext,
): MissingFieldAction {
  return (code) => {
    const destination = MISSING_FIELD_DESTINATIONS.get(code);
    if (destination === undefined) return undefined;
    return () =>
      controls.closeAndThen(() =>
        navigation.navigateToField(destination(getValues(), context)),
      );
  };
}

export function EventDiscordPreviewButton({
  kind,
  organizationId,
  context,
}: {
  kind: PreviewKind;
  organizationId: number;
  context?: DiscordPreviewContext;
}) {
  const { t } = useTranslation('discordPreview');
  const form = useFormContext<FormValues>();
  const viewerId = useUserStore((s) => s.currentUser?.pk);
  const navigation = useEventFormNavigation();
  const title = kindTitle(t)[kind]();
  const testId = `discord-preview-${kind}`;

  if (!context) {
    return (
      <DiscordPreviewButton
        queryKey={[]}
        title={title}
        data-testid={testId}
        body={
          <p data-testid="discord-preview-unavailable" className="text-sm">
            {t('status.unavailable')}
          </p>
        }
      />
    );
  }

  const fetchPreview = () => {
    const values = form.getValues();
    const { mode, creating } = valuesModeFor(context);
    return previewEventDiscordMessage({
      kind,
      context: toApiContext(context),
      values: toPreviewValues(values, mode, { creating }),
      open_signups: openSignupsFromForm(
        values as Parameters<typeof openSignupsFromForm>[0],
      ),
    });
  };

  return (
    <DiscordPreviewButton
      queryKey={eventDiscordPreviewKeys.preview(kind, context, viewerId)}
      title={title}
      data-testid={testId}
      fetchPreview={fetchPreview}
      render={(data, controls) => (
        <EventPreviewBody
          data={data}
          organizationId={organizationId}
          missingFieldAction={
            navigation
              ? missingFieldActions(
                  navigation,
                  controls,
                  () => form.getValues(),
                  context,
                )
              : undefined
          }
        />
      )}
    />
  );
}
