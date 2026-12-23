import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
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
    <Select
      value={value}
      onValueChange={(v) => onChange(v as MemberRole)}
      disabled={disabled}
    >
      <SelectTrigger
        className="w-full sm:w-36"
        aria-label={label}
        data-testid={testId}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {(Object.keys(ROLE_LABELS) as MemberRole[]).map((role) => (
          <SelectItem key={role} value={role}>
            {ROLE_LABELS[role]}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
