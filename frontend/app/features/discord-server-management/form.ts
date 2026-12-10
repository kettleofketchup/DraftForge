import { z } from 'zod';
import { sortFlags } from './copy';
import { PermissionFlagSchema, type ServerManagementConfig } from './schemas';

const roleName = z
  .string()
  .max(100, 'Use at most 100 characters')
  .refine((value) => value.trim().length > 0, 'Enter a role name');

export const ServerManagementFormSchema = z.object({
  enabled: z.boolean(),
  admin_role_name: roleName,
  staff_role_name: roleName,
  admin_permissions: z.array(PermissionFlagSchema),
  staff_permissions: z.array(PermissionFlagSchema),
});

export type ServerManagementFormValues = z.infer<
  typeof ServerManagementFormSchema
>;

export const EMPTY_FORM: ServerManagementFormValues = {
  enabled: false,
  admin_role_name: 'DF Admin',
  staff_role_name: 'DF Staff',
  admin_permissions: [],
  staff_permissions: [],
};

export function pickFormValues(
  config: ServerManagementConfig,
): ServerManagementFormValues {
  return {
    enabled: config.state === 'enabled',
    admin_role_name: config.admin_role.name,
    staff_role_name: config.staff_role.name,
    admin_permissions: sortFlags(config.admin_role.permissions),
    staff_permissions: sortFlags(config.staff_role.permissions),
  };
}
