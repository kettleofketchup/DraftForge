import { z } from 'zod';

// backend/tournament/views/tournament.py TournamentViewSet.viewer
export const TournamentViewerSchema = z.object({
  can_edit_tournament: z.boolean(),
  discord_management_enabled: z.boolean(),
  can_manage_discord_channels: z.boolean(),
});

export type TournamentViewer = z.infer<typeof TournamentViewerSchema>;
