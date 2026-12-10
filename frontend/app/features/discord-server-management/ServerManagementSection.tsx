import { zodResolver } from '@hookform/resolvers/zod';
import { useQueryClient } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { useEffect, useState, type ReactNode, type RefObject } from 'react';
import {
  useForm,
  useWatch,
  type FieldErrors,
  type UseFormReturn,
} from 'react-hook-form';
import { toast } from 'sonner';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import {
  submitForm,
  type SettingsFormUnit,
} from '~/components/patterns/settingsSaveBar';
import { Alert, AlertDescription, AlertTitle } from '~/components/ui/alert';
import { DestructiveButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import { Form } from '~/components/ui/form';
import { Skeleton } from '~/components/ui/skeleton';
import { Switch } from '~/components/ui/switch';
import { useStartDiscordConnect } from '~/features/discord-connect/queries';
import { blockerText } from '~/features/discord-permissions/copy';
import type { PermissionQuery } from '~/features/discord-permissions/queries';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { SERVER_MANAGEMENT_SECTION_ID } from './access';
import { CategoryList } from './CategoryList';
import {
  COPY,
  ENABLE_REQUIRES,
  errorText,
  managementError,
  SETUP_LABELS,
  sortFlags,
  type RoleSlotKey,
} from './copy';
import {
  EMPTY_FORM,
  pickFormValues,
  ServerManagementFormSchema,
  type ServerManagementFormValues,
} from './form';
import { GUILD_CHECK_KEYS, PermissionMatrix } from './PermissionMatrix';
import {
  useManagementChecks,
  useResetServerManagement,
  useServerManagement,
  useUpdateServerManagement,
} from './queries';
import { serverManagementKeys } from './queryKeys';
import { RoleSlot } from './RoleSlot';
import type { ServerManagementConfig, ServerManagementPatch } from './schemas';
import { SetupChecklist } from './SetupChecklist';
import { holdersLeft, parseSummary, SyncStatus } from './SyncStatus';

const log = getLogger('DiscordServerManagement');

const RENAME_FAILURES = new Set(['discord_error', 'role_above_bot']);

type RenameErrors = Partial<Record<RoleSlotKey, string>>;

function hierarchyBlockers(checks: PermissionQuery) {
  return GUILD_CHECK_KEYS.flatMap(
    (key) => checks.results.get(key)?.blockers ?? [],
  ).filter((b) => b.code === 'role_above_bot');
}

function EnableSwitch({
  form,
  config,
  canManage,
}: {
  form: UseFormReturn<ServerManagementFormValues>;
  config: ServerManagementConfig;
  canManage: boolean;
}) {
  const enabled = useWatch({ control: form.control, name: 'enabled' });
  const [confirmOff, setConfirmOff] = useState(false);
  const missing = ENABLE_REQUIRES.filter(
    (key) => config.setup[key].status !== 'ok',
  );
  const blocked = !enabled && missing.length > 0;
  const set = (value: boolean) =>
    form.setValue('enabled', value, { shouldDirty: true });

  return (
    <div className="flex flex-col gap-1">
      <label className="flex items-center gap-3 text-sm font-medium">
        <Switch
          checked={enabled}
          disabled={!canManage || blocked || config.stale}
          data-testid="org-dsm-enable"
          aria-label={COPY.enable}
          onCheckedChange={(on) => {
            if (!on && config.state === 'enabled') setConfirmOff(true);
            else set(on);
          }}
        />
        {COPY.enable}
      </label>
      <p className="text-xs text-muted-foreground">{COPY.enableHelp}</p>
      {blocked && (
        <p
          className="text-xs text-muted-foreground"
          data-testid="org-dsm-enable-reason"
        >
          Finish setup first:{' '}
          {missing.map((key) => SETUP_LABELS[key]).join(', ')}.
        </p>
      )}
      <ConfirmDialog
        open={confirmOff}
        onOpenChange={setConfirmOff}
        variant="destructive"
        title={COPY.disableTitle}
        description={COPY.disableBody}
        confirmLabel="Turn off"
        confirmTestId="org-dsm-disable-confirm"
        contentTestId="org-dsm-disable-dialog"
        onConfirm={() => {
          set(false);
          setConfirmOff(false);
        }}
      />
    </div>
  );
}

function ServerManagementBody({
  organizationId,
  config,
  form,
  checks,
  renameErrors,
  isDirty,
}: {
  organizationId: number;
  config: ServerManagementConfig;
  form: UseFormReturn<ServerManagementFormValues>;
  checks: PermissionQuery;
  renameErrors: RenameErrors;
  isDirty: boolean;
}) {
  const canManage = config.viewer.can_manage;
  const upgrade = useStartDiscordConnect(organizationId, 'server_management');
  const reset = useResetServerManagement(organizationId);
  const [confirmReset, setConfirmReset] = useState(false);
  const startUpgrade = () =>
    upgrade.mutate(undefined, {
      onError: (err) =>
        toast.error(extractApiError(err) ?? 'Could not reach Discord'),
    });
  const upgradeDisabled = isDirty || upgrade.isPending || upgrade.isSuccess;
  const summary = parseSummary(config.sync.summary);
  const hierarchy = hierarchyBlockers(checks);
  const botRoleName =
    hierarchy.find((b) => b.bot_role_name)?.bot_role_name ?? null;
  const preview = config.role_members_preview;

  return (
    <Form {...form}>
      <div className="mt-4 flex flex-col gap-6">
        {checks.state === 'error' && (
          <Alert variant="destructive" data-testid="org-dsm-checks-error">
            <AlertTitle>Could not check Discord permissions</AlertTitle>
            <AlertDescription>
              {extractApiError(checks.error) ??
                'Diagnostics are unavailable. Recheck before relying on these permissions.'}
            </AlertDescription>
          </Alert>
        )}
        {!canManage && (
          <p
            className="text-sm text-muted-foreground"
            data-testid="org-dsm-read-only"
          >
            {COPY.readOnly}
          </p>
        )}
        {config.stale && (
          <Alert variant="destructive" data-testid="org-dsm-stale">
            <AlertTriangle className="size-4" />
            <AlertTitle>{COPY.staleTitle}</AlertTitle>
            <AlertDescription className="flex flex-col gap-2">
              <p>{COPY.staleBody}</p>
              {canManage && (
                <div>
                  <DestructiveButton
                    type="button"
                    size="sm"
                    data-testid="org-dsm-reset"
                    onClick={() => setConfirmReset(true)}
                  >
                    Reset
                  </DestructiveButton>
                </div>
              )}
            </AlertDescription>
          </Alert>
        )}
        {config.state === 'revoking' && (
          <Alert data-testid="org-dsm-revoking">
            <AlertDescription className="flex flex-col gap-1">
              <p>{COPY.revoking(holdersLeft(summary))}</p>
              {(summary.blockers ?? []).map((b, i) => (
                <p key={i} className="text-muted-foreground">
                  Blocked: {b.code.replaceAll('_', ' ')}
                </p>
              ))}
            </AlertDescription>
          </Alert>
        )}
        <SetupChecklist
          setup={config.setup}
          canManage={canManage}
          onUpgrade={startUpgrade}
          upgradeDisabled={upgradeDisabled}
        />
        <EnableSwitch form={form} config={config} canManage={canManage} />
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">{COPY.roles}</h3>
          <p
            className="text-xs text-muted-foreground"
            data-testid="org-dsm-roster-preview"
          >
            {preview.linked} linked · {preview.unlinked} without Discord
            {preview.unverified_link
              ? ` · ${preview.unverified_link} with an unverified link`
              : ''}
          </p>
          {(['admin', 'staff'] as const).map((which) => (
            <RoleSlot
              key={which}
              orgId={organizationId}
              which={which}
              slot={config[`${which}_role`]}
              otherId={
                config[`${which === 'admin' ? 'staff' : 'admin'}_role`].id
              }
              form={form}
              canManage={canManage}
              renameError={renameErrors[which] ?? null}
              botRoleName={botRoleName}
            />
          ))}
          {hierarchy.length > 0 && (
            <Alert data-testid="org-dsm-hierarchy-warning">
              <AlertTriangle className="size-4" />
              <AlertDescription className="flex flex-col gap-1">
                {hierarchy.map((b, i) => (
                  <p key={`${b.role_id ?? i}`}>{blockerText(b)}</p>
                ))}
              </AlertDescription>
            </Alert>
          )}
        </div>
        <CategoryList
          orgId={organizationId}
          categories={config.categories}
          canManage={canManage}
          checks={checks}
          listsEnabled={config.verified && !config.stale}
        />
        <PermissionMatrix
          form={form}
          canManage={canManage}
          categories={config.categories}
          results={checks.results}
          onUpgrade={startUpgrade}
          upgradeDisabled={upgradeDisabled}
        />
        <SyncStatus
          orgId={organizationId}
          sync={config.sync}
          canManage={canManage}
          checks={checks}
        />
      </div>
      <ConfirmDialog
        open={confirmReset}
        onOpenChange={setConfirmReset}
        variant="destructive"
        title={COPY.resetTitle}
        description={COPY.resetBody}
        confirmLabel="Reset"
        isLoading={reset.isPending}
        confirmTestId="org-dsm-reset-confirm"
        onConfirm={() =>
          reset.mutate(undefined, {
            onSuccess: () => setConfirmReset(false),
            onError: (err) => {
              setConfirmReset(false);
              toast.error(errorText(err, 'Could not reset'));
            },
          })
        }
      />
    </Form>
  );
}

export function useServerManagementSection(
  organizationId: number,
  enabled: boolean,
  sectionsRef: RefObject<SettingsDialogHandle<string> | null>,
): { content: ReactNode; unit?: SettingsFormUnit } {
  const qc = useQueryClient();
  const config = useServerManagement(organizationId, enabled);
  const data = config.data;
  const update = useUpdateServerManagement(organizationId);
  const checks = useManagementChecks(
    organizationId,
    data?.guild_id ?? null,
    enabled && !!data?.verified && !data.stale,
  );
  const form = useForm<ServerManagementFormValues>({
    resolver: zodResolver(ServerManagementFormSchema),
    defaultValues: data ? pickFormValues(data) : EMPTY_FORM,
  });
  const [renameErrors, setRenameErrors] = useState<RenameErrors>({});
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => {
    if (!data) return;
    if (!form.formState.isDirty) form.reset(pickFormValues(data));
    setHydrated(true);
  }, [data, form]);

  const isDirty = form.formState.isDirty;

  const onSubmit = async (
    values: ServerManagementFormValues,
  ): Promise<boolean> => {
    const dirty = (name: keyof ServerManagementFormValues) =>
      form.getFieldState(name).isDirty;
    const changes: Partial<ServerManagementPatch> = {};
    if (dirty('enabled')) changes.enabled = values.enabled;
    if (dirty('admin_role_name'))
      changes.admin_role_name = values.admin_role_name.trim();
    if (dirty('staff_role_name'))
      changes.staff_role_name = values.staff_role_name.trim();
    if (dirty('admin_permissions'))
      changes.admin_permissions = sortFlags(values.admin_permissions);
    if (dirty('staff_permissions'))
      changes.staff_permissions = sortFlags(values.staff_permissions);
    try {
      const saved = await update.mutateAsync(changes);
      setRenameErrors({});
      form.reset(pickFormValues(saved));
      return true;
    } catch (err) {
      const body = managementError(err);
      const message = errorText(err, 'Could not save server management');
      log.warn('dsm_save_failed', {
        organizationId,
        code: body?.code ?? null,
      });
      const renamed = (['admin', 'staff'] as const).filter(
        (which) => changes[`${which}_role_name`] != null,
      );
      if (body && RENAME_FAILURES.has(body.code) && renamed.length) {
        const next: RenameErrors = {};
        for (const which of renamed) {
          form.resetField(`${which}_role_name`);
          next[which] = message;
        }
        setRenameErrors(next);
      }
      if (body?.code === 'setup_incomplete' || body?.code === 'stale_config')
        void qc.invalidateQueries({
          queryKey: serverManagementKeys.configs(organizationId),
        });
      toast.error(message);
      return false;
    }
  };

  const onInvalid =
    (select: boolean) =>
    (errors: FieldErrors<ServerManagementFormValues>): void => {
      const message = Object.values(errors)[0]?.message;
      if (select)
        sectionsRef.current?.selectSection(SERVER_MANAGEMENT_SECTION_ID);
      toast.error('Please fix the highlighted fields', {
        description: typeof message === 'string' ? message : undefined,
      });
    };

  const canManage = data?.viewer.can_manage === true;
  const unit: SettingsFormUnit = {
    id: SERVER_MANAGEMENT_SECTION_ID,
    isDirty: enabled && isDirty,
    save: (opts) =>
      submitForm(form, onSubmit, onInvalid(opts?.select !== false)),
    discard: () => {
      setRenameErrors({});
      if (data) form.reset(pickFormValues(data));
    },
  };

  const content = (
    <section
      data-testid="org-settings-server-management"
      className="rounded-lg border border-border p-6"
    >
      <h2 className="text-lg font-semibold">{COPY.title}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{COPY.intro}</p>
      {config.isError && (
        <p
          className="mt-4 text-sm text-destructive"
          data-testid="org-dsm-error"
          role="alert"
        >
          {extractApiError(config.error) ??
            'Failed to load server management settings'}
        </p>
      )}
      {!data && !config.isError && (
        <div
          className="mt-4 flex flex-col gap-3"
          role="status"
          aria-label="Loading server management"
        >
          <Skeleton className="h-9 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      )}
      {data && hydrated && (
        <ServerManagementBody
          organizationId={organizationId}
          config={data}
          form={form}
          checks={checks}
          renameErrors={renameErrors}
          isDirty={isDirty}
        />
      )}
    </section>
  );

  return canManage ? { content, unit } : { content };
}
