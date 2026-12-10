import { useState, type ReactNode } from 'react';
import { useWatch, type UseFormReturn } from 'react-hook-form';
import { SecondaryButton } from '~/components/ui/buttons';
import { Switch } from '~/components/ui/switch';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '~/components/ui/table';
import { blockerText } from '~/features/discord-permissions/copy';
import type {
  Blocker,
  PermissionCheckResult,
} from '~/features/discord-permissions/schemas';
import {
  categoryDenyText,
  COPY,
  DEFAULT_MATRIX_FLAGS,
  EXTRA_MATRIX_FLAGS,
  guildBitText,
  matrixLabel,
  notAppliedText,
  ROLE_LABELS,
  sortFlags,
  type RoleSlotKey,
} from './copy';
import type { ServerManagementFormValues } from './form';
import type { ManagedCategoryConfig, PermissionFlag } from './schemas';

export const GUILD_CHECK_KEYS = [
  'server-manage-roles',
  'server-manage-channels',
  'server-move-members',
] as const;

export type BitLack =
  | { kind: 'guild' }
  | { kind: 'category'; category: string };

function guildResult(
  results: Map<string, PermissionCheckResult>,
): PermissionCheckResult | undefined {
  return GUILD_CHECK_KEYS.map((key) => results.get(key)).find(
    (r) => r?.base_granted != null,
  );
}

/** Why the bot cannot grant `flag`, from the live management checks. */
export function bitLacks(
  flag: PermissionFlag,
  results: Map<string, PermissionCheckResult>,
  categories: readonly ManagedCategoryConfig[],
): BitLack[] {
  const guild = guildResult(results);
  if (guild?.bypass) return [];
  if (guild?.base_granted && !guild.base_granted.includes(flag))
    return [{ kind: 'guild' }];
  const lacks: BitLack[] = [];
  for (const category of categories) {
    if (category.state !== 'active') continue;
    const result = results.get(`category-${category.channel_id}`);
    if (!result?.granted || result.bypass) continue;
    if (!result.granted.includes(flag))
      lacks.push({ kind: 'category', category: category.name });
  }
  return lacks;
}

export function manageOverwriteBlockers(
  results: Map<string, PermissionCheckResult>,
): Blocker[] {
  const out: Blocker[] = [];
  for (const result of results.values())
    for (const blocker of result.blockers)
      if (blocker.code === 'manage_permissions_requires_overwrite')
        out.push(blocker);
  return out;
}

const ROLES: readonly RoleSlotKey[] = ['admin', 'staff'];

export function PermissionMatrix({
  form,
  canManage,
  categories,
  results,
  onUpgrade,
  upgradeDisabled,
}: {
  form: UseFormReturn<ServerManagementFormValues>;
  canManage: boolean;
  categories: readonly ManagedCategoryConfig[];
  results: Map<string, PermissionCheckResult>;
  onUpgrade: () => void;
  upgradeDisabled: boolean;
}) {
  const values = {
    admin: useWatch({ control: form.control, name: 'admin_permissions' }),
    staff: useWatch({ control: form.control, name: 'staff_permissions' }),
  };
  const extraOn = EXTRA_MATRIX_FLAGS.some(
    (flag) => values.admin.includes(flag) || values.staff.includes(flag),
  );
  const [showMore, setShowMore] = useState(extraOn);
  const flags =
    showMore || extraOn
      ? [...DEFAULT_MATRIX_FLAGS, ...EXTRA_MATRIX_FLAGS]
      : DEFAULT_MATRIX_FLAGS;

  const toggle = (role: RoleSlotKey, flag: PermissionFlag, on: boolean) => {
    const current = values[role];
    const next = on
      ? sortFlags([...current, flag])
      : current.filter((f) => f !== flag);
    form.setValue(`${role}_permissions`, next, {
      shouldDirty: true,
      shouldValidate: true,
    });
  };

  const notes: { key: string; flag: PermissionFlag; node: ReactNode }[] = [];
  const overwriteBlockers = manageOverwriteBlockers(results);
  for (const flag of flags) {
    const lacks = bitLacks(flag, results, categories);
    for (const lack of lacks)
      notes.push({
        key: `${flag}-${lack.kind === 'guild' ? 'guild' : lack.category}`,
        flag,
        node:
          lack.kind === 'guild' ? (
            <>
              {guildBitText(flag)}{' '}
              {canManage && (
                <SecondaryButton
                  type="button"
                  size="sm"
                  disabled={upgradeDisabled}
                  data-testid={`org-dsm-perm-upgrade-${flag}`}
                  onClick={onUpgrade}
                >
                  {COPY.grant}
                </SecondaryButton>
              )}
            </>
          ) : (
            categoryDenyText(flag, lack.category)
          ),
      });
    const enabled = values.admin.includes(flag) || values.staff.includes(flag);
    if (enabled)
      for (const category of categories)
        if (category.bits_not_authorized.includes(flag))
          notes.push({
            key: `${flag}-auth-${category.id}`,
            flag,
            node: `${matrixLabel(flag)}: ${notAppliedText(category.name)}`,
          });
    if (flag === 'MANAGE_ROLES' && values.admin.includes(flag))
      overwriteBlockers.forEach((blocker, i) =>
        notes.push({
          key: `${flag}-overwrite-${i}`,
          flag,
          node: `${blockerText(blocker)}${
            blocker.channels.length
              ? ` Channels: ${blocker.channels.join(', ')}.`
              : ''
          }`,
        }),
      );
  }

  return (
    <div className="flex flex-col gap-2" data-testid="org-dsm-permissions">
      <h3 className="text-sm font-semibold">{COPY.permissions}</h3>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Permission</TableHead>
            {ROLES.map((role) => (
              <TableHead key={role} className="text-center">
                {ROLE_LABELS[role]}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {flags.map((flag) => {
            const lacking = bitLacks(flag, results, categories).length > 0;
            return (
              <TableRow key={flag}>
                <TableCell>{matrixLabel(flag)}</TableCell>
                {ROLES.map((role) => {
                  const checked = values[role].includes(flag);
                  return (
                    <TableCell key={role} className="text-center">
                      <Switch
                        checked={checked}
                        disabled={!canManage || (!checked && lacking)}
                        aria-label={`${ROLE_LABELS[role]} ${matrixLabel(flag)}`}
                        data-testid={`org-dsm-perm-${role}-${flag}`}
                        onCheckedChange={(on) => toggle(role, flag, on)}
                      />
                    </TableCell>
                  );
                })}
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
      {!extraOn && (
        <div>
          <SecondaryButton
            type="button"
            size="sm"
            data-testid="org-dsm-perm-more"
            onClick={() => setShowMore((v) => !v)}
          >
            {showMore ? COPY.fewerPermissions : COPY.morePermissions}
          </SecondaryButton>
        </div>
      )}
      {notes.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm text-muted-foreground">
          {notes.map((note) => (
            <li key={note.key} data-testid={`org-dsm-perm-note-${note.flag}`}>
              {note.node}
            </li>
          ))}
        </ul>
      )}
      <p
        className="text-xs text-muted-foreground"
        data-testid="org-dsm-mute-hint"
      >
        {COPY.muteHint}
      </p>
    </div>
  );
}
