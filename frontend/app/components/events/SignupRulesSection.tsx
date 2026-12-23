/**
 * Self sign-up rules for every event, series and org-defaults form. The
 * roster rule (roll call) lives in ReadyCheckConfigSection. Every form schema
 * merges signupRulesSchema and signupAdmissionConfigSchema (through
 * discordConfigSchema), so the narrowing cast below is sound.
 */

import type { Control, FieldValues } from 'react-hook-form';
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
import { EVENT_SECTION_FIELDS } from './form/settingsFields';
import {
  RESTRICTED_MEMBER_POLICIES,
  RESTRICTED_MEMBER_POLICY_LABELS,
  type signupAdmissionConfigSchema,
  type signupRulesSchema,
} from './schemas';

type SignupRulesFields = z.input<typeof signupRulesSchema> &
  Pick<z.input<typeof signupAdmissionConfigSchema>, 'restricted_member_policy'>;

const RESTRICTED_META = EVENT_SECTION_FIELDS.approval.restricted_member_policy;
const ON_BEHALF_META = EVENT_SECTION_FIELDS.approval.allow_on_behalf_signups;
const RESTRICTED_TEST_ID = 'signup-rules-restricted_member_policy';

interface SignupRulesSectionProps<T extends FieldValues & SignupRulesFields> {
  control: Control<T>;
}

export function SignupRulesSection<T extends FieldValues & SignupRulesFields>({
  control: parentControl,
}: SignupRulesSectionProps<T>) {
  const control = parentControl as unknown as Control<SignupRulesFields>;

  return (
    <div className="space-y-4" data-testid="signup-rules-section">
      <h4 className="text-sm font-semibold text-foreground">Signup Rules</h4>
      <FormField
        control={control}
        name="allow_user_signups"
        render={({ field }) => (
          <FormItem className="flex items-center gap-3">
            <FormControl>
              <input
                type="checkbox"
                checked={!!field.value}
                onChange={field.onChange}
                data-testid="signup-rules-allow_user_signups"
                className="h-4 w-4 rounded border-border accent-primary"
              />
            </FormControl>
            <div>
              <FormLabel className="text-sm font-medium cursor-pointer">
                Members can sign themselves up
              </FormLabel>
              <FormDescription className="text-xs">
                When off, only organizers can add players.
              </FormDescription>
            </div>
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="allow_on_behalf_signups"
        render={({ field }) => (
          <FormItem className="flex items-center gap-3">
            <FormControl>
              <input
                type="checkbox"
                checked={!!field.value}
                onChange={field.onChange}
                data-testid="signup-rules-allow_on_behalf_signups"
                className="h-4 w-4 rounded border-border accent-primary"
              />
            </FormControl>
            <div>
              <FormLabel className="text-sm font-medium cursor-pointer">
                {ON_BEHALF_META.label}
              </FormLabel>
              <FormDescription className="text-xs">
                {ON_BEHALF_META.description}
              </FormDescription>
            </div>
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="restricted_member_policy"
        render={({ field }) => (
          <FormItem>
            <FormLabel>{RESTRICTED_META.label}</FormLabel>
            {/* Bare Select, not BrandSelect: matches the neutral selects in these dialogs (component-substitutions.md exception). */}
            <Select
              onValueChange={field.onChange}
              value={field.value ?? 'ignore'}
            >
              <FormControl>
                <SelectTrigger
                  className="w-full"
                  data-testid={RESTRICTED_TEST_ID}
                >
                  <SelectValue />
                </SelectTrigger>
              </FormControl>
              <SelectContent>
                {RESTRICTED_MEMBER_POLICIES.map((policy) => (
                  <SelectItem
                    key={policy}
                    value={policy}
                    data-testid={`${RESTRICTED_TEST_ID}-${policy}`}
                  >
                    {RESTRICTED_MEMBER_POLICY_LABELS[policy]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FormDescription className="text-xs">
              {RESTRICTED_META.description}
            </FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
    </div>
  );
}
