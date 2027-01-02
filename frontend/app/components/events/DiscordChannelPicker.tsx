import { RefreshCw, Volume2, X } from 'lucide-react';
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ComponentPropsWithoutRef,
} from 'react';
import { getDiscordChannels, type DiscordChannel } from '~/components/api/api';
import { Button } from '~/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';

type TriggerA11yProps = Pick<
  ComponentPropsWithoutRef<'button'>,
  'id' | 'aria-describedby' | 'aria-invalid' | 'aria-labelledby'
>;

type ChannelSource =
  | { organizationId: number; loader?: undefined }
  | {
      organizationId?: undefined;
      /** Must be stable: a new function makes the picker load again. */
      loader: (refresh: boolean) => Promise<DiscordChannel[]>;
    };

type DiscordChannelPickerProps = TriggerA11yProps &
  ChannelSource & {
    value: string;
    onChange: (channelId: string) => void;
    disabled?: boolean;
    kind?: 'text' | 'voice';
    clearable?: { label: string; fallbackChannelId?: string };
    'data-testid'?: string;
  };

export function DiscordChannelPicker({
  organizationId,
  loader,
  value,
  onChange,
  disabled,
  kind = 'text',
  clearable,
  'data-testid': testId,
  ...triggerProps
}: DiscordChannelPickerProps) {
  const [channels, setChannels] = useState<DiscordChannel[]>([]);
  const [channelsKind, setChannelsKind] = useState(kind);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latestRequest = useRef(0);

  if (channelsKind !== kind) {
    setChannelsKind(kind);
    setChannels([]);
  }

  const fetchChannels = useCallback(
    async (refresh = false) => {
      const load =
        loader ??
        (organizationId &&
          (() => getDiscordChannels(organizationId, refresh, kind)));
      if (!load) return;
      const request = ++latestRequest.current;
      setLoading(true);
      setError(null);
      try {
        const result = await load(refresh);
        if (request === latestRequest.current) setChannels(result);
      } catch {
        if (request === latestRequest.current)
          setError('Failed to load channels');
      } finally {
        if (request === latestRequest.current) setLoading(false);
      }
    },
    [organizationId, loader, kind],
  );

  useEffect(() => {
    fetchChannels();
  }, [fetchChannels]);

  const fallbackName = clearable?.fallbackChannelId
    ? channels.find((ch) => ch.id === clearable.fallbackChannelId)?.name
    : undefined;
  const emptyLabel = clearable
    ? fallbackName
      ? `${clearable.label} (#${fallbackName})`
      : clearable.label
    : 'Select channel';

  return (
    <div className="flex items-center gap-2">
      <Select
        value={value}
        onValueChange={onChange}
        disabled={disabled || loading}
      >
        <SelectTrigger
          {...triggerProps}
          className="w-full min-w-0"
          data-testid={testId}
        >
          <SelectValue placeholder={loading ? 'Loading...' : emptyLabel} />
        </SelectTrigger>
        <SelectContent>
          {error && (
            <div className="px-2 py-1.5 text-sm text-error">{error}</div>
          )}
          {channels.length === 0 && !error && !loading && (
            <div className="px-2 py-1.5 text-sm text-muted-foreground">
              No {kind} channels found
            </div>
          )}
          {channels.map((ch) => (
            <SelectItem
              key={ch.id}
              value={ch.id}
              data-testid={testId ? `${testId}-option-${ch.id}` : undefined}
            >
              <span className="flex items-center gap-1.5">
                {kind === 'voice' ? (
                  <Volume2
                    className="h-3.5 w-3.5 text-muted-foreground"
                    aria-hidden="true"
                  />
                ) : (
                  <span className="text-muted-foreground">#</span>
                )}
                {ch.name}
                {ch.type_label !== kind && (
                  <span className="text-xs text-muted-foreground">
                    ({ch.type_label})
                  </span>
                )}
              </span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {clearable && value !== '' && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          touch={false}
          className="shrink-0"
          onClick={() => onChange('')}
          disabled={disabled}
          aria-label="Clear channel"
          title="Clear channel"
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
        onClick={() => fetchChannels(true)}
        disabled={loading}
        title="Refresh channels"
      >
        <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
      </Button>
    </div>
  );
}
