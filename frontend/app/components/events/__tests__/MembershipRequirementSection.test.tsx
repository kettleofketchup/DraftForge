// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { describe, expect, it, vi } from 'vitest';
import { Form } from '~/components/ui/form';
import { MembershipRequirementSection } from '../MembershipRequirementSection';
import type { MembershipRequirement } from '../schemas';

const ROLE = '111111111111111111';

vi.mock('../DiscordRolePicker', () => ({
  DiscordRolePicker: (p: {
    organizationId: number;
    value: string[];
    onChange: (roles: string[]) => void;
    placeholder?: string;
  }) => (
    <button
      type="button"
      data-testid="role-picker"
      data-org={p.organizationId}
      data-value={p.value.join(',')}
      onClick={() => p.onChange([ROLE])}
    >
      {p.placeholder}
    </button>
  ),
}));

function Harness({
  requirement,
  onValues,
}: {
  requirement: MembershipRequirement;
  onValues?: (roles: string[] | undefined) => void;
}) {
  const form = useForm({
    defaultValues: {
      membership_requirement: requirement,
      membership_discord_role_ids: [] as string[],
    },
  });
  onValues?.(form.watch('membership_discord_role_ids'));
  return (
    <Form {...form}>
      <MembershipRequirementSection control={form.control} organizationId={7} />
    </Form>
  );
}

describe('MembershipRequirementSection', () => {
  it('shows the current requirement and hides roles outside role mode', () => {
    render(<Harness requirement="org_member" />);
    expect(screen.getByTestId('membership-requirement')).toHaveTextContent(
      'Organization members',
    );
    expect(screen.queryByTestId('role-picker')).toBeNull();
  });

  it('picks membership roles for the organization in role mode', () => {
    const seen: (string[] | undefined)[] = [];
    render(
      <Harness
        requirement="discord_role"
        onValues={(roles) => seen.push(roles)}
      />,
    );
    const picker = screen.getByTestId('role-picker');
    expect(picker).toHaveAttribute('data-org', '7');
    expect(picker).toHaveTextContent('Select membership roles');
    fireEvent.click(picker);
    expect(seen.at(-1)).toEqual([ROLE]);
  });
});
