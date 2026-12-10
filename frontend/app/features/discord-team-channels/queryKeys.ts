import type { TeamChannelScope } from './schemas';

const ALL = ['discordTeamChannels'] as const;

export const teamChannelKeys = {
  all: ALL,
  scope: ({ kind, id }: TeamChannelScope) =>
    [...ALL, 'scope', kind, id] as const,
  channels: (scope: TeamChannelScope, viewerPk: number) =>
    [...teamChannelKeys.scope(scope), 'channels', viewerPk] as const,
  access: (scope: TeamChannelScope, viewerPk: number) =>
    [...teamChannelKeys.scope(scope), 'access', viewerPk] as const,
  job: (jobId: string, viewerPk: number) =>
    [...ALL, 'job', jobId, viewerPk] as const,
};
