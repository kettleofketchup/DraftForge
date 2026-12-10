/**
 * Members-only signups for every event, series and org-defaults form. Every
 * form schema merges signupAdmissionConfigSchema (through discordConfigSchema),
 * so the narrowing cast below is sound.
 */

import { useWatch, type Control, type FieldValues } from 'react-hook-form';
import type { z } from 'zod';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { DiscordRolePicker } from './DiscordRolePicker';
import { EVENT_SECTION_FIELDS } from './form/settingsFields';
import {
  MEMBERSHIP_REQUIREMENTS,
  type MembershipRequirement,
  type signupAdmissionConfigSchema,
} from './schemas';

type MembershipFields = z.input<typeof signupAdmissionConfigSchema>;

export const MEMBERSHIP_REQUIREMENT_LABELS: Record<
  MembershipRequirement,
  string
> = {
  none: 'Anyone',
  org_member: 'Organization members',
  discord_guild: "Members of the organization's Discord server",
  discord_role: 'Holders of a Discord role',
};

const REQUIREMENT_META = EVENT_SECTION_FIELDS.approval.membership_requirement;
const ROLES_META = EVENT_SECTION_FIELDS.approval.membership_discord_role_ids;
const TEST_ID = 'membership-requirement';

interface MembershipRequirementSectionProps<
  T extends FieldValues & MembershipFields,
> {
  control: Control<T>;
  organizationId: number;
}

export function MembershipRequirementSection<
  T extends FieldValues & MembershipFields,
>({
  control: parentControl,
  organizationId,
}: MembershipRequirementSectionProps<T>) {
  const control = parentControl as unknown as Control<MembershipFields>;
  const requirement = useWatch({ control, name: 'membership_requirement' });

  return (
    <div className="space-y-4" data-testid="membership-requirement-section">
      <FormField
        control={control}
        name="membership_requirement"
        render={({ field }) => (
          <FormItem>
            <FormLabel>{REQUIREMENT_META.label}</FormLabel>
            {/* Bare Select, not BrandSelect: matches the neutral selects in these dialogs (component-substitutions.md exception). */}
            <Select
              onValueChange={field.onChange}
              value={field.value ?? 'none'}
            >
              <FormControl>
                <SelectTrigger className="w-full" data-testid={TEST_ID}>
                  <SelectValue />
                </SelectTrigger>
              </FormControl>
              <SelectContent>
                {MEMBERSHIP_REQUIREMENTS.map((value) => (
                  <SelectItem
                    key={value}
                    value={value}
                    data-testid={`${TEST_ID}-${value}`}
                  >
                    {MEMBERSHIP_REQUIREMENT_LABELS[value]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FormDescription className="text-xs">
              {REQUIREMENT_META.description}
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      {requirement === 'discord_role' && (
        <FormField
          control={control}
          name="membership_discord_role_ids"
          render={({ field }) => (
            <FormItem data-testid="membership-roles">
              <FormLabel>{ROLES_META.label}</FormLabel>
              <FormControl>
                <DiscordRolePicker
                  organizationId={organizationId}
                  value={field.value ?? []}
                  onChange={field.onChange}
                  placeholder="Select membership roles"
                />
              </FormControl>
              <FormDescription className="text-xs">
                {ROLES_META.description}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
      )}
    </div>
  );
}
