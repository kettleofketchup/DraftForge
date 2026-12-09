import { zodResolver } from '@hookform/resolvers/zod';
import { useQueryClient } from '@tanstack/react-query';
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react';
import { useForm, type FieldErrors, type Resolver } from 'react-hook-form';
import { toast } from 'sonner';

import {
  useSectionSidebarLayout,
  type SettingsSection,
} from '~/components/patterns/SectionSidebarLayout';
import { DIALOG_WIDE_CSS } from '~/components/reusable/modal';
import {
  CancelButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import { ConfirmDialog, InfoDialog } from '~/components/ui/dialogs';
import { Form } from '~/components/ui/form';
import { ScrollArea } from '~/components/ui/scroll-area';
import { Skeleton } from '~/components/ui/skeleton';
import type { OrgFeatureAccess } from '~/features/org-features';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { cn } from '~/lib/utils';
import { ConnectionDmDeliveryTab } from './ConnectionDmDeliveryTab';
import { ConnectionGeneralTab } from './ConnectionGeneralTab';
import { ConnectionInboundTab } from './ConnectionInboundTab';
import { ConnectionMmrPullTab } from './ConnectionMmrPullTab';
import { ConnectionMmrPushTab } from './ConnectionMmrPushTab';
import {
  ConnectionPromotionTab,
  isBindingDraftDirty,
  type BindingDraft,
} from './ConnectionPromotionTab';
import { ConnectionRecoveryPanel } from './ConnectionRecoveryPanel';
import { ConnectionRunsTab } from './ConnectionRunsTab';
import { TokenSecret } from './TokenSecret';
import {
  canManageConnections,
  splitCredential,
  useArchiveConnection,
  useConnection,
  useConnectionQueryHygiene,
  useCreateConnection,
  useIssueConnectionKey,
  useRevokeConnectionKey,
  useUpdateConnection,
} from './connectionQueries';
import { connectionKeys } from './connectionQueryKeys';
import {
  ConnectionFormSchema,
  buildConnectionCreate,
  buildConnectionPatch,
  connectionErrorCode,
  connectionErrorField,
  connectionErrorMessage,
  connectionFormDefaults,
  connectionFormValues,
  operationLabelList,
  type ApiConnection,
  type ConnectionForm,
  type IssuedKey,
} from './connectionSchemas';
import {
  connectionSectionItems,
  invalidConnectionSections,
  type ConnectionSectionValue,
} from './connectionSections';
import { useApiTokens } from './queries';
import type { ApiUserRef } from './schemas';

const log = getLogger('ConnectionDialog');

const INVALID_CONTROL =
  '[aria-invalid="true"]:not(:disabled):not([aria-disabled="true"])';

function errorMessages(error: unknown): string[] {
  if (!error || typeof error !== 'object') return [];
  const { message, ...rest } = error as { message?: unknown };
  if (typeof message === 'string' && message) return [message];
  return Object.entries(rest)
    .filter(([key]) => key !== 'ref' && key !== 'type')
    .flatMap(([, value]) => errorMessages(value));
}

function sectionErrorMessages(
  errors: FieldErrors<ConnectionForm>,
  section: ConnectionSectionValue,
): string[] {
  const messages = new Set<string>();
  for (const field of Object.keys(errors) as (keyof ConnectionForm)[]) {
    const owners = invalidConnectionSections({ [field]: errors[field] });
    if (owners.includes(section)) {
      for (const message of errorMessages(errors[field])) messages.add(message);
    }
  }
  return [...messages];
}

export interface ConnectionDialogProps {
  orgId: number;
  access: OrgFeatureAccess;
  /** null opens the create form. */
  connectionId: number | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated?: (connectionId: number) => void;
  /** Local unsaved state, for the host's close and navigation guard. */
  onDirtyChange?: (dirty: boolean) => void;
  /** The org's saved member count, for pull request estimates. */
  memberCount?: number | null;
  returnFocusRef?: RefObject<HTMLElement | null>;
}

/**
 * A portaled, explicit-save editor. It renders no <form>, so neither Enter
 * nor its buttons can submit a host form it is rendered inside.
 */
export function ConnectionDialog(props: ConnectionDialogProps) {
  const { orgId, access, open, onOpenChange } = props;
  const allowed = canManageConnections(access);
  useConnectionQueryHygiene(orgId, access);
  useEffect(() => {
    if (open && !allowed) onOpenChange(false);
  }, [open, allowed, onOpenChange]);
  if (!open || !allowed) return null;
  // Remounting on org, viewer or connection drops drafts and shown keys.
  return (
    <ConnectionEditor
      key={`${orgId}:${access.viewerPk}:${props.connectionId ?? 'new'}`}
      {...props}
    />
  );
}

type KeyAction = 'issue' | 'rotate' | 'revoke' | 'archive' | 'discard' | null;

function ConnectionEditor({
  orgId,
  access,
  connectionId,
  onOpenChange,
  onCreated,
  onDirtyChange,
  memberCount,
  returnFocusRef,
}: ConnectionDialogProps) {
  const queryClient = useQueryClient();
  const detail = useConnection(orgId, access, connectionId);
  const latest = detail.data ?? null;
  const tokens = useApiTokens(orgId, access);
  const create = useCreateConnection(orgId, access);
  const update = useUpdateConnection(orgId, access);
  const archive = useArchiveConnection(orgId, access);
  const revoke = useRevokeConnectionKey(orgId, access);
  const [secret, setSecret] = useState<IssuedKey | null>(null);
  const issue = useIssueConnectionKey(orgId, access, setSecret);

  const [base, setBase] = useState<ApiConnection | null>(null);
  const [rejected, setRejected] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<KeyAction>(null);
  const [tab, setTab] = useState<ConnectionSectionValue>('general');
  const [revealed, setRevealed] = useState<ReadonlySet<ConnectionSectionValue>>(
    () => new Set(),
  );
  const focusTarget = useRef<ConnectionSectionValue | null>(null);
  const [focusSeq, setFocusSeq] = useState(0);
  const [summarySection, setSummarySection] =
    useState<ConnectionSectionValue | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const [launchScope] = useState(
    () =>
      returnFocusRef?.current?.closest<HTMLElement>(
        '[data-testid="org-settings-api-access"], [data-testid="org-settings-modal"]',
      ) ??
      document.querySelector<HTMLElement>('[data-testid="org-settings-modal"]'),
  );
  const confirmFocusRef = useRef<HTMLElement | null>(null);
  const closingRef = useRef(false);
  const openConfirm = (action: KeyAction): void => {
    const active = document.activeElement;
    confirmFocusRef.current =
      active instanceof HTMLElement && dialogRef.current?.contains(active)
        ? active
        : null;
    setConfirm(action);
  };
  const restoreLaunchFocus = (): void => {
    const opener = returnFocusRef?.current;
    const scope = launchScope?.isConnected ? launchScope : document;
    const manage =
      connectionId == null
        ? null
        : scope.querySelector<HTMLElement>(
            `[data-testid="api-connection-manage-${connectionId}"]`,
          );
    const add = scope.querySelector<HTMLElement>(
      '[data-testid="api-connection-create"]',
    );
    const host =
      launchScope?.closest<HTMLElement>('[data-testid="org-settings-modal"]') ??
      document.querySelector<HTMLElement>('[data-testid="org-settings-modal"]');
    [opener, manage, add, host].find((node) => node?.isConnected)?.focus();
  };
  useEffect(() => {
    if (confirm || secret || closingRef.current) return;
    const frame = requestAnimationFrame(() => {
      if (closingRef.current) return;
      const content = dialogRef.current;
      if (!content?.isConnected) return;
      const previous = confirmFocusRef.current;
      if (!previous) return;
      confirmFocusRef.current = null;
      (previous.isConnected && content.contains(previous)
        ? previous
        : content
      ).focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [confirm, secret]);
  const [runId, setRunId] = useState<string | null>(null);
  const onRunStarted = useCallback((id: string) => {
    setRunId(id);
    setTab('runs');
  }, []);
  const memberCountRef = useRef(memberCount);
  useEffect(() => {
    memberCountRef.current = memberCount;
  }, [memberCount]);

  const baseRef = useRef<ApiConnection | null>(null);
  useEffect(() => {
    baseRef.current = base;
  }, [base]);
  const resolver = useCallback<Resolver<ConnectionForm>>(
    (values, context, options) =>
      zodResolver(
        ConnectionFormSchema(baseRef.current, {
          memberCount: memberCountRef.current,
        }),
      )(values, context, options) as ReturnType<Resolver<ConnectionForm>>,
    [],
  );
  const form = useForm<ConnectionForm>({
    resolver,
    defaultValues: connectionFormDefaults(),
  });
  const { isDirty: formDirty } = form.formState;
  const [bindingDraft, setBindingDraft] = useState<BindingDraft | null>(null);
  const bindingsDirty = isBindingDraftDirty(bindingDraft);
  const isDirty = formDirty || bindingsDirty;

  const adopt = useCallback(
    (row: ApiConnection): void => {
      setBase(row);
      baseRef.current = row;
      setRejected(false);
      setServerError(null);
      form.reset(connectionFormValues(row));
    },
    [form],
  );

  // A clean draft follows the server; a dirty one is kept and flagged stale.
  useEffect(() => {
    if (!latest) return;
    if (base === null || !form.formState.isDirty) {
      if (latest !== base) adopt(latest);
    }
  }, [latest, base, form, adopt]);

  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);

  // Our own save caches the new row before `save` adopts it; a real
  // concurrent edit comes back as `configuration_changed` instead.
  const stale =
    rejected ||
    (!update.isPending &&
      base !== null &&
      latest !== null &&
      latest.config_version !== base.config_version);
  const readOnly = Boolean(latest?.archived_at);
  const creating = connectionId == null;

  const keyOwners = useMemo(() => {
    const owners = new Map<number, ApiUserRef | null>();
    for (const token of tokens.data ?? []) owners.set(token.id, token.user);
    return owners;
  }, [tokens.data]);

  const showError = (err: unknown, fallback: string): void => {
    const code = connectionErrorCode(err);
    toast.error(
      code ? connectionErrorMessage(code) : (extractApiError(err) ?? fallback),
    );
  };

  const save = async (values: ConnectionForm): Promise<void> => {
    setServerError(null);
    try {
      if (creating) {
        const [body, credential] = splitCredential(
          buildConnectionCreate(values),
        );
        const row = await create.mutateAsync({ body, credential });
        adopt(row);
        toast.success('Connection created');
        onCreated?.(row.id);
        return;
      }
      if (!base) return;
      const [patch, credential] = splitCredential(
        buildConnectionPatch(base, values),
      );
      if (!credential && Object.keys(patch).length === 1) {
        form.reset(connectionFormValues(base));
        return;
      }
      const row = await update.mutateAsync({
        connectionId: base.id,
        patch,
        credential,
      });
      adopt(row);
      toast.success('Connection saved');
    } catch (err) {
      const code = connectionErrorCode(err);
      log.error('Failed to save API connection', { orgId, connectionId, code });
      if (code === 'configuration_changed') {
        setRejected(true);
        if (connectionId != null) {
          void queryClient.invalidateQueries({
            queryKey: connectionKeys.detail(
              orgId,
              access.viewerPk,
              connectionId,
            ),
          });
        }
        return;
      }
      const message = code
        ? connectionErrorMessage(code)
        : (extractApiError(err) ?? 'Could not save the connection');
      const field = code ? connectionErrorField(code) : null;
      if (field) form.setError(field, { message });
      else setServerError(message);
    }
  };

  const revealInvalid = (invalid: FieldErrors<ConnectionForm>): void => {
    const owners = invalidConnectionSections(invalid);
    const first = owners[0];
    if (!first) return;
    setRevealed((prev) =>
      owners.every((owner) => prev.has(owner))
        ? prev
        : new Set([...prev, ...owners]),
    );
    setTab(first);
    setSummarySection(null);
    focusTarget.current = first;
    setFocusSeq((n) => n + 1);
  };

  const submit = (): void => {
    void form.handleSubmit(save, revealInvalid)();
  };

  useEffect(() => {
    const target = focusTarget.current;
    if (!target) return;
    if (tab !== target) {
      focusTarget.current = null;
      return;
    }
    const frame = requestAnimationFrame(() => {
      focusTarget.current = null;
      const panel = dialogRef.current?.querySelector<HTMLElement>(
        `[role="tabpanel"][data-section="${target}"]`,
      );
      if (!panel) return;
      const control = panel.querySelector<HTMLElement>(INVALID_CONTROL);
      if (control) {
        control.focus();
        return;
      }
      const heading = panel.querySelector<HTMLElement>('h3') ?? panel;
      heading.tabIndex = -1;
      heading.setAttribute('aria-describedby', 'api-connection-section-errors');
      setSummarySection(target);
      heading.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [focusSeq, tab]);

  const reload = (): void => {
    if (latest) adopt(latest);
  };

  // Rebases the draft onto the latest version; the result still needs Save.
  const reapply = (): void => {
    if (!latest || !base) return;
    const from = connectionFormValues(base);
    const draft = form.getValues();
    adopt(latest);
    for (const field of Object.keys(draft) as (keyof ConnectionForm)[]) {
      if (JSON.stringify(draft[field]) !== JSON.stringify(from[field])) {
        form.setValue(field, draft[field], { shouldDirty: true });
      }
    }
  };

  const runIssue = async (rotate: boolean): Promise<void> => {
    if (!latest) return;
    try {
      await issue.mutateAsync({
        connectionId: latest.id,
        rotate,
        ...(latest.legacy_multi_credential
          ? { confirmed_operations: latest.operations }
          : {}),
      });
    } catch (err) {
      log.error('Failed to issue connection key', {
        orgId,
        connectionId: latest.id,
        code: connectionErrorCode(err),
      });
      showError(err, 'Could not issue the key');
    }
  };

  const runRevoke = async (): Promise<void> => {
    if (!latest) return;
    try {
      await revoke.mutateAsync(latest.id);
      toast.success('Key revoked');
    } catch (err) {
      log.error('Failed to revoke connection key', {
        orgId,
        connectionId: latest.id,
        code: connectionErrorCode(err),
      });
      showError(err, 'Could not revoke the key');
    }
  };

  const runArchive = async (): Promise<void> => {
    if (!latest) return;
    try {
      await archive.mutateAsync(latest.id);
      toast.success('Connection archived');
    } catch (err) {
      log.error('Failed to archive connection', {
        orgId,
        connectionId: latest.id,
        code: connectionErrorCode(err),
      });
      showError(err, 'Could not archive the connection');
    }
  };

  const requestClose = (): void => {
    if (isDirty) openConfirm('discard');
    else {
      closingRef.current = true;
      onOpenChange(false);
    }
  };

  const saving = create.isPending || update.isPending;
  const keyPending = issue.isPending || revoke.isPending;
  const loading = !creating && !latest;
  const title = creating
    ? 'Add API connection'
    : (latest?.name ?? 'Connection');
  const errors = form.formState.errors;

  const sectionContent: Record<ConnectionSectionValue, React.ReactNode> = {
    general: (
      <ConnectionGeneralTab
        form={form}
        saved={latest}
        readOnly={readOnly}
        onArchive={creating ? undefined : () => openConfirm('archive')}
        archiving={archive.isPending}
      />
    ),
    inbound: (
      <ConnectionInboundTab
        form={form}
        saved={latest}
        dirty={formDirty || creating}
        readOnly={readOnly}
        access={access}
        keyOwners={keyOwners}
        pending={keyPending}
        onIssue={() =>
          latest?.legacy_multi_credential
            ? openConfirm('issue')
            : void runIssue(false)
        }
        onRotate={() => openConfirm('rotate')}
        onRevoke={() => openConfirm('revoke')}
      />
    ),
    push: (
      <ConnectionMmrPushTab
        form={form}
        saved={latest}
        dirty={formDirty || creating}
        readOnly={readOnly}
        orgId={orgId}
        access={access}
        onRunStarted={onRunStarted}
      />
    ),
    pull: (
      <ConnectionMmrPullTab
        form={form}
        saved={latest}
        dirty={formDirty || creating}
        readOnly={readOnly}
        orgId={orgId}
        access={access}
        memberCount={memberCount}
        onRunStarted={onRunStarted}
      />
    ),
    promotion: (
      <ConnectionPromotionTab
        form={form}
        saved={latest}
        dirty={formDirty || creating}
        readOnly={readOnly}
        orgId={orgId}
        access={access}
        onRunStarted={onRunStarted}
        bindingDraft={bindingDraft}
        onBindingDraftChange={setBindingDraft}
      />
    ),
    dm_delivery: (
      <ConnectionDmDeliveryTab
        form={form}
        saved={latest}
        dirty={formDirty || creating}
        readOnly={readOnly}
        orgId={orgId}
        access={access}
        onRunStarted={onRunStarted}
      />
    ),
    runs: latest && (
      <ConnectionRunsTab
        orgId={orgId}
        access={access}
        connectionId={latest.id}
        selectedRunId={runId}
        onSelectRun={setRunId}
      />
    ),
    recovery: latest && (
      <ConnectionRecoveryPanel
        orgId={orgId}
        access={access}
        connection={latest}
        readOnly={readOnly}
      />
    ),
  };
  const sections: SettingsSection<ConnectionSectionValue>[] =
    connectionSectionItems({
      saved: latest,
      draft: form.watch(),
      access,
      creating,
      revealed,
      errors,
      bindingsDirty,
    }).map((section) => ({
      ...section,
      mountPolicy: section.value === 'promotion' ? 'always' : 'active',
      content: sectionContent[section.value],
    }));
  const sectionKey = sections.map((section) => section.value).join('|');
  useEffect(() => {
    if (!sectionKey.split('|').includes(tab)) setTab('general');
  }, [sectionKey, tab]);
  const summaryMessages =
    summarySection && summarySection === tab
      ? sectionErrorMessages(errors, summarySection)
      : [];
  const summaryLabel =
    sections.find((section) => section.value === summarySection)?.label ??
    'This section';
  const { frame, panels, isMobile } = useSectionSidebarLayout({
    open: true,
    sections,
    testIdPrefix: 'api-connection',
    searchable: false,
    navLabel: 'Connection sections',
    sidebarWidth: '13rem',
    value: tab,
    onValueChange: setTab,
  });

  return (
    <>
      <Dialog
        open
        onOpenChange={(next) => {
          if (!next) requestClose();
        }}
      >
        <DialogContent
          ref={dialogRef}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            restoreLaunchFocus();
          }}
          className={cn(DIALOG_WIDE_CSS)}
          onPointerDownOutside={(e) => e.preventDefault()}
          onInteractOutside={(e) => e.preventDefault()}
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              e.target instanceof HTMLInputElement &&
              e.currentTarget.contains(e.target)
            ) {
              e.preventDefault();
              e.stopPropagation();
            }
          }}
          data-testid="api-connection-dialog"
        >
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>
              Save applies the connection settings. Key actions, tests, recovery
              and event bindings take effect immediately.
            </DialogDescription>
          </DialogHeader>

          {stale && (
            <div
              role="status"
              className="flex flex-col gap-2 rounded-md border border-warning/40 p-3 text-sm sm:flex-row sm:items-center"
              data-testid="api-connection-conflict"
            >
              <span className="flex-1">
                Someone else saved this connection. Your draft is kept: reload
                their version, or reapply your changes on top of it and review
                before saving.
              </span>
              <SecondaryButton
                type="button"
                size="sm"
                onClick={reapply}
                disabled={
                  !latest ||
                  !base ||
                  latest.config_version === base.config_version
                }
                data-testid="api-connection-reapply"
              >
                Reapply my changes
              </SecondaryButton>
              <SecondaryButton
                type="button"
                size="sm"
                onClick={reload}
                disabled={!latest}
                data-testid="api-connection-reload"
              >
                Reload
              </SecondaryButton>
            </div>
          )}

          {detail.isError && (
            <p className="text-sm text-destructive" role="alert">
              {extractApiError(detail.error) ?? 'Failed to load the connection'}
            </p>
          )}

          {loading && !detail.isError ? (
            <Skeleton className="h-48 w-full" />
          ) : (
            <Form {...form}>
              {frame(
                <ScrollArea
                  data-testid="api-connection-body"
                  className={cn(
                    'min-h-0 flex-1 overflow-hidden',
                    isMobile ? '-mx-6' : '-mr-6',
                  )}
                  viewportProps={{
                    className: isMobile ? 'px-7 py-1' : 'py-1 pl-1 pr-7',
                  }}
                >
                  {panels}
                </ScrollArea>,
              )}
            </Form>
          )}

          {summaryMessages.length > 0 && (
            <div
              id="api-connection-section-errors"
              role="alert"
              className="text-sm text-destructive"
              data-testid="api-connection-section-errors"
            >
              <p className="font-medium">
                {summaryLabel} has errors to fix before saving:
              </p>
              <ul className="list-disc pl-5">
                {summaryMessages.map((message) => (
                  <li key={message}>{message}</li>
                ))}
              </ul>
            </div>
          )}
          {serverError && (
            <p
              role="alert"
              className="text-sm font-medium text-destructive"
              data-testid="api-connection-error"
            >
              {serverError}
            </p>
          )}
          <p className="sr-only" aria-live="polite">
            {saving ? 'Saving' : ''}
          </p>

          <DialogFooter className="flex-row justify-end gap-2">
            <CancelButton
              type="button"
              onClick={requestClose}
              disabled={saving}
              data-testid="api-connection-cancel"
            >
              {isDirty ? 'Cancel' : 'Close'}
            </CancelButton>
            {!readOnly && (
              <PrimaryButton
                type="button"
                onClick={submit}
                disabled={saving || loading || (!formDirty && !creating)}
                data-testid="api-connection-save"
              >
                {saving ? 'Saving...' : creating ? 'Create' : 'Save'}
              </PrimaryButton>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <InfoDialog
        open={secret !== null}
        onOpenChange={(next) => {
          if (!next) setSecret(null);
        }}
        title="Key issued"
        description="Copy this key now. You won't be able to see it again."
        closeLabel="Done"
        data-testid="api-connection-key-dialog"
      >
        {secret && (
          <TokenSecret token={secret.token} testIdPrefix="api-connection-key" />
        )}
      </InfoDialog>
      <ConfirmDialog
        open={confirm === 'issue'}
        onOpenChange={(next) => {
          if (!next) setConfirm(null);
        }}
        title="Issue a key with these grants?"
        description={`The new key holds: ${operationLabelList(latest?.operations ?? [])}. Any migrated personal tokens on this connection stop working.`}
        confirmLabel="Issue"
        variant="warning"
        isLoading={issue.isPending}
        onConfirm={() => runIssue(false)}
        confirmTestId="api-connection-issue-confirm"
        cancelTestId="api-connection-issue-cancel"
      />
      <ConfirmDialog
        open={confirm === 'rotate'}
        onOpenChange={(next) => {
          if (!next) setConfirm(null);
        }}
        title="Rotate key?"
        description={
          latest?.legacy_multi_credential
            ? `Every current key stops working immediately. The new key holds: ${operationLabelList(latest.operations)}.`
            : 'The current key stops working immediately. Services using it must switch to the new key.'
        }
        confirmLabel="Rotate"
        variant="warning"
        isLoading={issue.isPending}
        onConfirm={() => runIssue(true)}
        confirmTestId="api-connection-rotate-confirm"
        cancelTestId="api-connection-rotate-cancel"
      />
      <ConfirmDialog
        open={confirm === 'revoke'}
        onOpenChange={(next) => {
          if (!next) setConfirm(null);
        }}
        title="Revoke key?"
        description="The key stops working immediately. Outbound sync on this connection is not affected; turn those directions off separately."
        confirmLabel="Revoke"
        variant="destructive"
        isLoading={revoke.isPending}
        onConfirm={runRevoke}
        confirmTestId="api-connection-revoke-confirm"
        cancelTestId="api-connection-revoke-cancel"
      />
      <ConfirmDialog
        open={confirm === 'archive'}
        onOpenChange={(next) => {
          if (!next) setConfirm(null);
        }}
        title="Archive connection?"
        description="Every direction turns off, the inbound key is revoked and the stored credential is removed. This can't be undone."
        confirmLabel="Archive"
        variant="destructive"
        isLoading={archive.isPending}
        onConfirm={runArchive}
        confirmTestId="api-connection-archive-confirm"
        cancelTestId="api-connection-archive-cancel"
      />
      <ConfirmDialog
        open={confirm === 'discard'}
        onOpenChange={(next) => {
          if (!next) setConfirm(null);
        }}
        title="Discard unsaved changes?"
        description="Your changes to this connection will be lost."
        confirmLabel="Discard"
        variant="destructive"
        onConfirm={() => {
          closingRef.current = true;
          setBindingDraft(null);
          form.reset(
            base ? connectionFormValues(base) : connectionFormDefaults(),
          );
          onOpenChange(false);
        }}
        confirmTestId="api-connection-discard-confirm"
        cancelTestId="api-connection-discard-cancel"
      />
    </>
  );
}
