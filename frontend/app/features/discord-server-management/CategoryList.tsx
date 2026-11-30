import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { getDiscordChannels } from '~/components/api/eventsAPI';
import { discordKeys } from '~/components/discord/queryKeys';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { DestructiveButton, SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import { Input } from '~/components/ui/input';
import { Switch } from '~/components/ui/switch';
import { DiscordPermissionBadge } from '~/features/discord-permissions/DiscordPermissionBadge';
import { permissionLabel } from '~/features/discord-permissions/copy';
import type { PermissionQuery } from '~/features/discord-permissions/queries';
import { ConfirmRequiredError } from './api';
import { COPY, errorText } from './copy';
import {
  useAddCategory,
  useIncludeChannel,
  useRemoveCategory,
  useUpdateCategory,
} from './queries';
import type { ConfirmRequired, ManagedCategoryConfig } from './schemas';

const LIST_STALE_MS = 5 * 60_000;
const NO_LOBBY = 'none';

function useGuildChannels(
  orgId: number,
  kind: 'voice' | 'category',
  enabled: boolean,
) {
  return useQuery({
    queryKey: [...discordKeys.channels(orgId), kind],
    queryFn: () => getDiscordChannels(orgId, false, kind),
    enabled,
    staleTime: LIST_STALE_MS,
    retry: false,
  });
}

function stateText(category: ManagedCategoryConfig): string {
  if (category.state === 'missing') return COPY.deletedInDiscord;
  if (category.state === 'removing') return 'Removing DraftForge overrides…';
  return category.origin === 'created' ? COPY.created : COPY.adopted;
}

function CategoryRow({
  orgId,
  category,
  canManage,
  checks,
  voice,
}: {
  orgId: number;
  category: ManagedCategoryConfig;
  canManage: boolean;
  checks: PermissionQuery;
  voice: { id: string; name: string; parent_id?: string | null }[];
}) {
  const update = useUpdateCategory(orgId);
  const remove = useRemoveCategory(orgId);
  const include = useIncludeChannel(orgId);
  const [removing, setRemoving] = useState(false);
  const [deleteChannel, setDeleteChannel] = useState(false);
  const children = voice.filter((c) => c.parent_id === category.channel_id);
  const lobbyName =
    voice.find((c) => c.id === category.lobby_channel_id)?.name ??
    category.lobby_channel_id;
  const active = category.state === 'active';

  const fail = (fallback: string) => (err: unknown) =>
    toast.error(errorText(err, fallback));

  return (
    <li
      className="flex flex-col gap-2 rounded-md border border-border p-3"
      data-testid={`org-dsm-category-${category.id}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{category.name}</span>
        <span
          className={
            category.state === 'missing'
              ? 'text-sm text-destructive'
              : 'text-sm text-muted-foreground'
          }
        >
          {stateText(category)}
        </span>
        {active && (
          <DiscordPermissionBadge
            operationLabel={`Manage ${category.name}`}
            result={checks.results.get(`category-${category.channel_id}`)}
            state={checks.state}
            data-testid={`org-dsm-category-badge-${category.id}`}
          />
        )}
      </div>
      {active &&
        (canManage ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span>Lobby</span>
            <BrandSelect
              value={category.lobby_channel_id ?? NO_LOBBY}
              disabled={update.isPending}
              onValueChange={(value) =>
                update.mutate(
                  {
                    categoryPk: category.id,
                    body: {
                      lobby_channel_id: value === NO_LOBBY ? null : value,
                    },
                  },
                  { onError: fail('Could not set the lobby') },
                )
              }
            >
              <BrandSelectTrigger
                className="w-full sm:w-56"
                data-testid={`org-dsm-category-lobby-${category.id}`}
              >
                <SelectValue />
              </BrandSelectTrigger>
              <BrandSelectContent>
                <BrandSelectItem value={NO_LOBBY}>
                  {COPY.noLobby}
                </BrandSelectItem>
                {category.lobby_channel_id &&
                  !children.some((c) => c.id === category.lobby_channel_id) && (
                    <BrandSelectItem value={category.lobby_channel_id}>
                      {lobbyName}
                    </BrandSelectItem>
                  )}
                {children.map((c) => (
                  <BrandSelectItem key={c.id} value={c.id}>
                    {c.name}
                  </BrandSelectItem>
                ))}
              </BrandSelectContent>
            </BrandSelect>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">
            Lobby: {category.lobby_channel_id ? lobbyName : COPY.noLobby}
          </p>
        ))}
      {category.excluded_channels.length > 0 && (
        <div className="flex flex-col gap-1 text-sm">
          <span className="text-muted-foreground">{COPY.excludedChannels}</span>
          <ul className="flex flex-col gap-1">
            {category.excluded_channels.map((channel) => (
              <li key={channel.id} className="flex items-center gap-2">
                <span>{channel.name}</span>
                {canManage && (
                  <SecondaryButton
                    type="button"
                    size="sm"
                    disabled={include.isPending}
                    data-testid={`org-dsm-include-${channel.id}`}
                    onClick={() =>
                      include.mutate(
                        {
                          categoryPk: category.id,
                          body: { channel_id: channel.id },
                        },
                        { onError: fail('Could not include this channel') },
                      )
                    }
                  >
                    {COPY.include}
                  </SecondaryButton>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {canManage && category.state !== 'removing' && (
        <div>
          <DestructiveButton
            type="button"
            size="sm"
            data-testid={`org-dsm-category-remove-${category.id}`}
            onClick={() => setRemoving(true)}
          >
            {COPY.removeCategory}
          </DestructiveButton>
        </div>
      )}
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        variant="destructive"
        title={
          category.state === 'missing'
            ? `Forget ${category.name}?`
            : `Stop managing ${category.name}?`
        }
        description={
          category.state === 'missing'
            ? 'The category was deleted in Discord. DraftForge stops tracking it.'
            : 'DraftForge removes its DF Admin and DF Staff overrides from the category and its channels. Other overrides stay.'
        }
        bodyContent={
          category.origin === 'created' && category.state === 'active' ? (
            <label className="flex items-center gap-2 text-sm">
              <Switch
                checked={deleteChannel}
                onCheckedChange={setDeleteChannel}
                data-testid={`org-dsm-category-delete-channel-${category.id}`}
              />
              Also delete the category in Discord if it is empty
            </label>
          ) : undefined
        }
        confirmLabel="Remove"
        isLoading={remove.isPending}
        confirmTestId={`org-dsm-category-remove-confirm-${category.id}`}
        onConfirm={() =>
          remove.mutate(
            { categoryPk: category.id, deleteChannel },
            {
              onSuccess: () => setRemoving(false),
              onError: (err) => {
                setRemoving(false);
                fail('Could not remove the category')(err);
              },
            },
          )
        }
      />
    </li>
  );
}

function ChannelList({ title, names }: { title: string; names: string[] }) {
  if (!names.length) return null;
  return (
    <div className="text-sm">
      <p className="font-medium">{title}</p>
      <ul className="list-inside list-disc">
        {names.map((name) => (
          <li key={name}>{name}</li>
        ))}
      </ul>
    </div>
  );
}

export function CategoryList({
  orgId,
  categories,
  canManage,
  checks,
  listsEnabled,
}: {
  orgId: number;
  categories: readonly ManagedCategoryConfig[];
  canManage: boolean;
  checks: PermissionQuery;
  listsEnabled: boolean;
}) {
  const voice = useGuildChannels(orgId, 'voice', listsEnabled);
  const guildCategories = useGuildChannels(
    orgId,
    'category',
    listsEnabled && canManage,
  );
  const add = useAddCategory(orgId);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');
  const [adopting, setAdopting] = useState<{
    channelId: string;
    name: string;
    confirm: ConfirmRequired | null;
  } | null>(null);

  const managedIds = new Set(categories.map((c) => c.channel_id));
  const offered = (guildCategories.data ?? []).filter(
    (c) => !managedIds.has(c.id),
  );

  const adopt = async (channelId: string, name: string, confirm: boolean) => {
    try {
      await add.mutateAsync({
        mode: 'adopt',
        name: null,
        channel_id: channelId,
        confirm,
      });
      setAdopting(null);
    } catch (err) {
      if (err instanceof ConfirmRequiredError && !confirm) {
        setAdopting({ channelId, name, confirm: err.confirm });
        return;
      }
      setAdopting(null);
      toast.error(errorText(err, 'Could not use this category'));
    }
  };

  const create = async () => {
    try {
      await add.mutateAsync({
        mode: 'create',
        name: newName.trim(),
        channel_id: null,
        confirm: false,
      });
      setCreating(false);
      setNewName('');
    } catch (err) {
      toast.error(errorText(err, 'Could not create the category'));
    }
  };

  const confirm = adopting?.confirm;
  return (
    <div className="flex flex-col gap-2" data-testid="org-dsm-categories">
      <h3 className="text-sm font-semibold">{COPY.categories}</h3>
      {categories.length === 0 && (
        <p className="text-sm text-muted-foreground">No categories yet.</p>
      )}
      <ul className="flex flex-col gap-2">
        {categories.map((category) => (
          <CategoryRow
            key={category.id}
            orgId={orgId}
            category={category}
            canManage={canManage}
            checks={checks}
            voice={voice.data ?? []}
          />
        ))}
      </ul>
      {canManage && (
        <div className="flex flex-wrap items-center gap-2">
          <BrandSelect
            value=""
            disabled={add.isPending || offered.length === 0}
            onValueChange={(id) => {
              const picked = offered.find((c) => c.id === id);
              if (picked) void adopt(picked.id, picked.name, false);
            }}
          >
            <BrandSelectTrigger
              className="w-full sm:w-56"
              data-testid="org-dsm-category-adopt"
            >
              <SelectValue placeholder={COPY.useExistingCategory} />
            </BrandSelectTrigger>
            <BrandSelectContent>
              {offered.map((c) => (
                <BrandSelectItem key={c.id} value={c.id}>
                  {c.name}
                </BrandSelectItem>
              ))}
            </BrandSelectContent>
          </BrandSelect>
          <SecondaryButton
            type="button"
            size="sm"
            data-testid="org-dsm-category-create"
            onClick={() => setCreating(true)}
          >
            {COPY.createCategory}
          </SecondaryButton>
        </div>
      )}
      <ConfirmDialog
        open={creating}
        onOpenChange={setCreating}
        title="Create a category"
        description="DraftForge creates the category and manages DF Admin and DF Staff permissions in it."
        bodyContent={
          <Input
            value={newName}
            maxLength={100}
            placeholder="Category name"
            aria-label="Category name"
            data-testid="org-dsm-category-create-name"
            onChange={(e) => setNewName(e.target.value)}
          />
        }
        confirmLabel="Create category"
        confirmDisabled={!newName.trim()}
        isLoading={add.isPending}
        confirmTestId="org-dsm-category-create-confirm"
        onConfirm={create}
      />
      <ConfirmDialog
        open={confirm != null}
        onOpenChange={(open) => {
          if (!open) setAdopting(null);
        }}
        variant="warning"
        title={`Use ${adopting?.name ?? 'this category'}?`}
        description="DraftForge will manage DF Admin and DF Staff overrides on this category and its channels."
        bodyContent={
          <div className="flex flex-col gap-2">
            <ChannelList
              title="DraftForge will leave these channels alone"
              names={(confirm?.excluded_channels ?? []).map((c) => c.name)}
            />
            <ChannelList
              title="DraftForge will replace these overrides"
              names={(confirm?.replaced_overwrites ?? []).map((c) => c.name)}
            />
            {(confirm?.unauthorized_bits ?? []).length > 0 && (
              <p className="text-sm">
                Not applied there, because you lack them in Discord:{' '}
                {(confirm?.unauthorized_bits ?? [])
                  .map(permissionLabel)
                  .join(', ')}
                .
              </p>
            )}
          </div>
        }
        confirmLabel="Use category"
        isLoading={add.isPending}
        confirmTestId="org-dsm-category-adopt-confirm"
        onConfirm={() =>
          adopting ? adopt(adopting.channelId, adopting.name, true) : undefined
        }
      />
    </div>
  );
}
