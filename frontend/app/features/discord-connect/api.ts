import api from '~/components/api/axios';
import {
  DiscordBotStatusSchema,
  DiscordInstallLinkSchema,
  type DiscordBotStatus,
  type DiscordInstallLink,
  type InstallTier,
} from './schemas';

export async function getDiscordBotStatus(
  orgId: number,
): Promise<DiscordBotStatus> {
  const response = await api.get(`/discord/organizations/${orgId}/bot-status/`);
  return DiscordBotStatusSchema.parse(response.data);
}

export async function getDiscordInstallLink(
  orgId: number,
  tier: InstallTier = 'base',
): Promise<DiscordInstallLink> {
  const response = await api.get(
    `/discord/organizations/${orgId}/install-link/`,
    tier === 'base' ? undefined : { params: { tier } },
  );
  return DiscordInstallLinkSchema.parse(response.data);
}
