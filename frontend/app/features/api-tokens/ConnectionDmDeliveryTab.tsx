import { SecondaryButton } from '~/components/ui/buttons';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { Switch } from '~/components/ui/switch';
import { TemplateFieldsEditor } from './ConnectionMappingEditor';
import type { ConnectionMmrPushTabProps } from './ConnectionMmrPushTab';
import { DM_DELIVERY_KINDS } from './connectionSchemas';
import {
  ActionNote,
  CredentialSlotFields,
  DirectionSwitch,
  featureLockReason,
  testBlockedReason,
  useConnectionTestAction,
} from './connectionSyncShared';

export type ConnectionDmDeliveryTabProps = ConnectionMmrPushTabProps;

export const DM_KIND_LABELS = {
  signup_reminder: 'Signup reminders',
  signup_confirmation: 'Signup confirmations',
  tournament_draft_link: 'Team draft links',
  tournament_herodraft_link: 'Hero draft links',
  lobby_info: 'Lobby info',
} as const;

export function ConnectionDmDeliveryTab({
  form,
  saved,
  dirty,
  readOnly,
  orgId,
  access,
  onRunStarted,
}: ConnectionDmDeliveryTabProps) {
  const auth = form.watch('outbound_auth');
  const test = useConnectionTestAction(orgId, access, saved, onRunStarted);
  const reason = testBlockedReason(saved, dirty);
  return (
    <div className="flex flex-col gap-6" data-testid="api-connection-dm-tab">
      <DirectionSwitch
        form={form}
        name="dm_delivery_enabled"
        label="Send DM ledger events"
        help="Tell this connection each time the bot DMs one of your members. Off by default."
        readOnly={readOnly}
        lockedReason={featureLockReason(access, 'dm_delivery')}
      />
      <p className="text-sm text-muted-foreground">
        Only DMs sent for this organization&apos;s events to its members are
        sent. No message text is included.
      </p>
      <FormField
        control={form.control}
        name="dm.path"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Endpoint path</FormLabel>
            <FormControl>
              <Input
                {...field}
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
                disabled={readOnly}
                data-testid="api-connection-dm-path"
              />
            </FormControl>
            <FormDescription>
              POSTs to the shared destination URL plus this relative path. Only{' '}
              {'{org_id}'} is filled in.
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <TemplateFieldsEditor
        form={form}
        name="dm.query"
        legend="Query fields"
        description="DM delivery query fields can use the Org ID variable only."
        scopes={['any']}
        readOnly={readOnly}
      />
      {auth === 'api_key_field' && (
        <CredentialSlotFields
          form={form}
          prefix="dm"
          allowBody={false}
          readOnly={readOnly}
        />
      )}
      <FormField
        control={form.control}
        name="dm.kinds"
        render={({ field }) => (
          <FormItem>
            <fieldset className="flex flex-col gap-3" disabled={readOnly}>
              <legend className="mb-2 text-sm font-semibold">Kinds</legend>
              {DM_DELIVERY_KINDS.map((kind) => (
                <div key={kind} className="flex items-center gap-3">
                  <Input
                    type="checkbox"
                    className="size-4 accent-primary"
                    id={`api-connection-dm-kind-${kind}`}
                    checked={field.value.includes(kind)}
                    disabled={readOnly}
                    onChange={(event) =>
                      field.onChange(
                        event.target.checked
                          ? [...field.value, kind]
                          : field.value.filter((value) => value !== kind),
                      )
                    }
                    data-testid={`api-connection-dm-kind-${kind}`}
                  />
                  <FormLabel htmlFor={`api-connection-dm-kind-${kind}`}>
                    {DM_KIND_LABELS[kind]}
                  </FormLabel>
                </div>
              ))}
            </fieldset>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={form.control}
        name="dm.include_unsent"
        render={({ field }) => (
          <FormItem>
            <div className="flex items-start gap-3">
              <FormControl>
                <Switch
                  checked={field.value}
                  onCheckedChange={field.onChange}
                  disabled={readOnly}
                  data-testid="api-connection-dm-include-unsent"
                />
              </FormControl>
              <FormLabel>Also report DMs that were not delivered</FormLabel>
            </div>
            <FormDescription>
              Includes failed and skipped DMs. Sent and unconfirmed outcomes are
              reported by default.
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <details className="text-sm">
        <summary className="cursor-pointer font-medium">Payload format</summary>
        <p className="mt-2 text-muted-foreground">
          Each event contains a delivery ID for deduplication, ledger ID and
          sequence, kind, status, timestamps, recipient Discord ID and related
          event or draft IDs. No message text, invite URLs, tokens or free-text
          errors are sent.
        </p>
      </details>
      <section
        className="flex flex-col gap-3 border-t border-border pt-4"
        aria-label="Test DM destination"
      >
        <p className="text-xs text-muted-foreground">
          Checks GET /health on the saved destination only. It sends no member
          data and works while DM delivery is off.
        </p>
        <div>
          <SecondaryButton
            type="button"
            size="sm"
            className="min-h-11 sm:min-h-8"
            disabled={reason !== null || test.pending}
            onClick={() => void test.run('dm_delivery')}
            data-testid="api-connection-dm-test"
          >
            Test destination health
          </SecondaryButton>
        </div>
        <ActionNote
          reason={reason}
          error={test.error}
          testId="api-connection-dm-action"
        />
      </section>
    </div>
  );
}
