import type { UseFormReturn } from 'react-hook-form';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import type { ApiConnection, ConnectionForm } from './connectionSchemas';
import { DirectionSwitch } from './connectionSyncShared';
export function ConnectionSurveyPushTab({
  form,
  saved,
  readOnly,
}: {
  form: UseFormReturn<ConnectionForm>;
  saved: ApiConnection | null;
  readOnly: boolean;
}) {
  const reason = saved?.survey_export_available
    ? null
    : 'Survey export unavailable: durable receiver storage is not enabled. Native responses stay in DraftForge and export intent remains held.';
  return (
    <div
      className="flex flex-col gap-6"
      data-testid="api-connection-survey-tab"
    >
      <h3 className="text-base font-semibold">Survey push</h3>
      <DirectionSwitch
        form={form}
        name="survey_push_enabled"
        label="Survey response push"
        help="Off by default. Sends private responses to the original survey destination, independently of promotion and MMR. Uses the General tab credential; no respondent token is exposed."
        readOnly={readOnly}
        lockedReason={reason}
      />
      {reason && (
        <p role="status" className="text-sm text-muted-foreground">
          {reason}
        </p>
      )}
      <FormField
        control={form.control}
        name="survey_push_config.path"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Survey receiver path</FormLabel>
            <FormControl>
              <Input
                {...field}
                disabled={readOnly}
                data-testid="api-connection-survey-path"
              />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="survey_push_config.remote_organization_id"
        render={({ field }) => (
          <FormItem>
            <FormLabel>
              Remote organization ID (blank uses this organization)
            </FormLabel>
            <FormControl>
              <Input
                {...field}
                value={field.value ?? ''}
                onChange={(e) => field.onChange(e.target.value || null)}
                disabled={readOnly}
                data-testid="api-connection-survey-remote-org"
              />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <p className="text-sm text-muted-foreground">
        Changing origin, path or remote organization never redirects an existing
        response. After repairing credentials or enabling this direction, use
        explicit retry in event survey delivery status. Saving does not resume
        held exports.
      </p>
    </div>
  );
}
