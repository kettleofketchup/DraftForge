import { RefreshCw, X } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { getDiscordRoles, type DiscordRole } from '~/components/api/api';
import { Badge } from '~/components/ui/badge';
import { Button } from '~/components/ui/button';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '~/components/ui/popover';
import { useDialogPortal } from '~/components/ui/portal-container';
import { cn } from '~/lib/utils';

type RoleSource =
  | { organizationId: number; loader?: undefined }
  | {
      organizationId?: undefined;
      /** Must be stable: a new function makes the picker load again. */
      loader: (refresh: boolean) => Promise<DiscordRole[]>;
    };

type DiscordRolePickerProps = RoleSource & {
  value: string[];
  onChange: (roleIds: string[]) => void;
  disabled?: boolean;
  placeholder?: string;
  /** At most one role, with a button to clear it. */
  single?: boolean;
  id?: string;
  'aria-labelledby'?: string;
  'data-testid'?: string;
};

export function DiscordRolePicker({
  organizationId,
  loader,
  value,
  onChange,
  disabled,
  placeholder = 'Select roles to mention',
  single = false,
  'data-testid': testId,
  ...triggerProps
}: DiscordRolePickerProps) {
  const [roles, setRoles] = useState<DiscordRole[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [triggerRef, dialog] = useDialogPortal();

  const fetchRoles = useCallback(
    async (refresh = false) => {
      const load =
        loader ??
        (organizationId && (() => getDiscordRoles(organizationId, refresh)));
      if (!load) return;
      setLoading(true);
      setError(null);
      try {
        const result = await load(refresh);
        setRoles(result);
      } catch {
        setError('Failed to load roles');
      } finally {
        setLoading(false);
      }
    },
    [organizationId, loader],
  );

  useEffect(() => {
    fetchRoles();
  }, [fetchRoles]);

  const toggleRole = (roleId: string) => {
    if (value.includes(roleId)) {
      onChange(value.filter((id) => id !== roleId));
    } else {
      onChange(single ? [roleId] : [...value, roleId]);
    }
    if (single) setOpen(false);
  };

  const selectedNames = roles
    .filter((r) => value.includes(r.id))
    .map((r) => r.name);

  return (
    <div className="flex items-center gap-2">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            {...triggerProps}
            ref={triggerRef}
            data-testid={testId}
            type="button"
            variant="outline"
            size="content"
            className="w-full min-w-0 shrink justify-start font-normal"
            disabled={disabled || loading}
          >
            {loading ? (
              'Loading...'
            ) : selectedNames.length > 0 ? (
              <div className="flex min-w-0 flex-wrap gap-1">
                {selectedNames.map((name) => (
                  <Badge key={name} variant="secondary" className="text-xs">
                    @{name}
                  </Badge>
                ))}
              </div>
            ) : single && value.length > 0 ? (
              'Unknown role'
            ) : (
              <span className="truncate text-muted-foreground">
                {placeholder}
              </span>
            )}
          </Button>
        </PopoverTrigger>
        <PopoverContent
          portalContainer={dialog}
          collisionBoundary={dialog ?? undefined}
          collisionPadding={8}
          className="flex max-h-(--radix-popover-content-available-height) w-64 flex-col p-2"
          align="start"
        >
          {error && (
            <div className="px-2 py-1.5 text-sm text-destructive">{error}</div>
          )}
          {roles.length === 0 && !error && !loading && (
            <div className="px-2 py-1.5 text-sm text-muted-foreground">
              No roles found
            </div>
          )}
          <div className="max-h-48 min-h-0 overflow-y-auto space-y-1">
            {[...roles]
              .sort((a, b) => b.position - a.position)
              .map((role) => (
                <button
                  key={role.id}
                  type="button"
                  onClick={() => toggleRole(role.id)}
                  className={cn(
                    'w-full text-left px-2 py-1.5 rounded text-sm flex items-center gap-2 hover:bg-accent',
                    value.includes(role.id) && 'bg-accent',
                  )}
                >
                  <div
                    className="w-3 h-3 rounded-full shrink-0"
                    style={{
                      backgroundColor: role.color
                        ? `#${role.color.toString(16).padStart(6, '0')}`
                        : '#99aab5',
                    }}
                  />
                  <span>@{role.name}</span>
                  {value.includes(role.id) && (
                    <span className="ml-auto text-xs text-muted-foreground">
                      &#10003;
                    </span>
                  )}
                </button>
              ))}
          </div>
        </PopoverContent>
      </Popover>
      {single && value.length > 0 && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          touch={false}
          className="shrink-0"
          onClick={() => onChange([])}
          disabled={disabled}
          aria-label="Clear role"
          title="Clear role"
          data-testid={testId ? `${testId}-clear` : undefined}
        >
          <X className="h-4 w-4" />
        </Button>
      )}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        touch={false}
        className="shrink-0"
        onClick={() => fetchRoles(true)}
        disabled={loading}
        title="Refresh roles"
      >
        <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
      </Button>
    </div>
  );
}
