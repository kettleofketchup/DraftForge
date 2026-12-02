import { useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import { toast } from 'sonner';
import { SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { AdoptRolePicker } from './AdoptRolePicker';
import {
  COPY,
  errorText,
  ROLE_HOLDERS,
  ROLE_LABELS,
  type RoleSlotKey,
} from './copy';
import type { ServerManagementFormValues } from './form';
import { useSetDfRole } from './queries';
import type { RoleSlotConfig } from './schemas';

function statusText(slot: RoleSlotConfig): string {
  if (!slot.id) return COPY.notSet;
  if (slot.missing) return COPY.deletedInDiscord;
  return slot.origin === 'created' ? COPY.created : COPY.adopted;
}

export function RoleSlot({
  orgId,
  which,
  slot,
  otherId,
  form,
  canManage,
  renameError,
  botRoleName,
}: {
  orgId: number;
  which: RoleSlotKey;
  slot: RoleSlotConfig;
  otherId: string | null;
  form: UseFormReturn<ServerManagementFormValues>;
  canManage: boolean;
  renameError: string | null;
  botRoleName: string | null;
}) {
  const setRole = useSetDfRole(orgId);
  const [picking, setPicking] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const [creating, setCreating] = useState(false);
  const name = form.watch(`${which}_role_name`);
  const isSet = !!slot.id && !slot.missing;
  const showActions = canManage && (!isSet || replacing);

  const create = async (): Promise<void> => {
    try {
      await setRole.mutateAsync({
        which,
        mode: 'create',
        role_id: null,
        clear_permissions: false,
        confirm: false,
      });
      setCreating(false);
      setReplacing(false);
    } catch (err) {
      setCreating(false);
      toast.error(errorText(err, 'Could not create the role'));
    }
  };

  return (
    <div
      className="flex flex-col gap-2 rounded-md border border-border p-3"
      data-testid={`org-dsm-role-${which}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium">{ROLE_LABELS[which]}</span>
        <span
          className={
            slot.missing
              ? 'text-sm text-destructive'
              : 'text-sm text-muted-foreground'
          }
          data-testid={`org-dsm-role-${which}-status`}
        >
          {statusText(slot)}
        </span>
      </div>
      <p className="text-xs text-muted-foreground">{ROLE_HOLDERS[which]}</p>
      <FormField
        control={form.control}
        name={`${which}_role_name`}
        render={({ field }) => (
          <FormItem>
            <FormLabel>Role name</FormLabel>
            <FormControl>
              <Input
                {...field}
                disabled={!canManage}
                maxLength={100}
                data-testid={`org-dsm-role-${which}-name`}
                className="w-full sm:w-64"
              />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      {renameError && (
        <p
          className="text-sm text-destructive"
          data-testid={`org-dsm-role-${which}-rename-error`}
        >
          {renameError}
        </p>
      )}
      {canManage && isSet && !replacing && (
        <div>
          <SecondaryButton
            type="button"
            size="sm"
            data-testid={`org-dsm-role-${which}-replace`}
            onClick={() => setReplacing(true)}
          >
            {COPY.replaceRole}
          </SecondaryButton>
        </div>
      )}
      {showActions && !picking && (
        <div className="flex flex-wrap gap-2">
          <SecondaryButton
            type="button"
            size="sm"
            data-testid={`org-dsm-role-${which}-create`}
            disabled={setRole.isPending}
            onClick={() => setCreating(true)}
          >
            {COPY.createRole}
          </SecondaryButton>
          <SecondaryButton
            type="button"
            size="sm"
            data-testid={`org-dsm-role-${which}-use-existing`}
            onClick={() => setPicking(true)}
          >
            {COPY.useExistingRole}
          </SecondaryButton>
          {replacing && (
            <SecondaryButton
              type="button"
              size="sm"
              onClick={() => setReplacing(false)}
            >
              Cancel
            </SecondaryButton>
          )}
        </div>
      )}
      {showActions && picking && (
        <AdoptRolePicker
          orgId={orgId}
          which={which}
          excludeIds={[slot.id, otherId].filter((id): id is string => !!id)}
          botRoleName={botRoleName}
          onDone={() => {
            setPicking(false);
            setReplacing(false);
          }}
        />
      )}
      <ConfirmDialog
        open={creating}
        onOpenChange={setCreating}
        title={`Create the ${slot.name || name} role?`}
        description={
          isSet
            ? 'DraftForge creates a new role with no server-wide permissions. The current role is removed from everyone and, if DraftForge created it, deleted.'
            : 'DraftForge creates a role with no server-wide permissions. Its powers come only from the managed categories.'
        }
        confirmLabel="Create role"
        isLoading={setRole.isPending}
        confirmTestId={`org-dsm-role-${which}-create-confirm`}
        onConfirm={create}
      />
    </div>
  );
}
