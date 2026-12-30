import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import type { MemberRole } from '../schemas';

const ROLE_LABELS: Record<MemberRole, string> = {
  player: 'Player',
  substitute: 'Substitute',
};

interface Props {
  value: MemberRole;
  onChange: (role: MemberRole) => void;
  label: string;
  disabled?: boolean;
  testId?: string;
}

export function RoleSelect({
  value,
  onChange,
  label,
  disabled,
  testId,
}: Props) {
  return (
    <BrandSelect
      value={value}
      onValueChange={(v) => onChange(v as MemberRole)}
      disabled={disabled}
    >
      <BrandSelectTrigger
        className="w-full sm:w-36"
        aria-label={label}
        data-testid={testId}
      >
        <SelectValue />
      </BrandSelectTrigger>
      <BrandSelectContent>
        {(Object.keys(ROLE_LABELS) as MemberRole[]).map((role) => (
          <BrandSelectItem key={role} value={role}>
            {ROLE_LABELS[role]}
          </BrandSelectItem>
        ))}
      </BrandSelectContent>
    </BrandSelect>
  );
}
