import { format } from 'date-fns';
import { Calendar, Link as LinkIcon, Trophy } from 'lucide-react';
import { useState } from 'react';

import { DotaMatchStatsModal } from '~/components/bracket/modals/DotaMatchStatsModal';
import { PlayerPopover } from '~/components/player/PlayerPopover';
import { Badge } from '~/components/ui/badge';
import { Button } from '~/components/ui/button';
import { Card, CardContent } from '~/components/ui/card';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import type { LeagueMatchType } from './schemas';

interface Props {
  match: LeagueMatchType;
}

export const LeagueMatchCard: React.FC<Props> = ({ match }) => {
  const [showStats, setShowStats] = useState(false);

  const hasResult = match.winning_team !== null;
  const radiantWon = hasResult && match.winning_team === match.radiant_team;
  const direWon = hasResult && match.winning_team === match.dire_team;
  const hasSteamLink = !!match.gameid;

  return (
    <>
      <Card
        className="min-w-0 hover:shadow-md transition-shadow"
        data-testid={`league-match-card-${match.pk}`}
      >
        <CardContent className="p-4">
          {/* Header: Tournament + Round */}
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <Trophy className="h-4 w-4 shrink-0 text-muted-foreground" />
              <span className="min-w-0 break-words text-sm text-muted-foreground">
                {match.tournament_name || 'Direct Match'}
              </span>
              {match.round && (
                <Badge variant="outline" className="text-xs">
                  Round {match.round}
                </Badge>
              )}
            </div>
            {hasSteamLink && (
              <Badge variant="secondary" className="text-xs">
                <LinkIcon className="h-3 w-3 mr-1" />
                Steam Linked
              </Badge>
            )}
          </div>

          {/* Captains Display */}
          <div className="flex items-center justify-between gap-2 sm:gap-4">
            {/* Radiant Captain */}
            <div
              data-winner={radiantWon ? 'radiant' : undefined}
              className={cn(
                'flex min-w-0 items-center gap-3 flex-1',
                radiantWon && 'ring-2 ring-inset ring-radiant rounded-lg p-2',
              )}
            >
              {match.radiant_captain ? (
                <PlayerPopover
                  player={match.radiant_captain}
                  className="min-w-0"
                >
                  <div className="flex min-w-0 flex-col items-center gap-1 text-center cursor-pointer sm:flex-row sm:gap-2 sm:text-left">
                    <UserAvatar
                      user={match.radiant_captain}
                      size="lg"
                      className="shrink-0"
                    />
                    <div className="min-w-0 max-w-full">
                      <p
                        data-captain-name
                        className="break-words font-medium text-radiant"
                      >
                        {DisplayName(match.radiant_captain)}
                      </p>
                      <p className="text-xs text-muted-foreground">Radiant</p>
                    </div>
                  </div>
                </PlayerPopover>
              ) : (
                <div className="text-muted-foreground">TBD</div>
              )}
            </div>

            {/* VS / Score */}
            <div className="shrink-0 text-center px-1 sm:px-4">
              {hasResult ? (
                <div className="whitespace-nowrap text-lg font-bold">
                  <span
                    className={
                      radiantWon ? 'text-radiant' : 'text-muted-foreground'
                    }
                  >
                    {radiantWon ? 'W' : 'L'}
                  </span>
                  <span className="mx-2">-</span>
                  <span
                    className={direWon ? 'text-dire' : 'text-muted-foreground'}
                  >
                    {direWon ? 'W' : 'L'}
                  </span>
                </div>
              ) : (
                <span className="text-muted-foreground font-medium">vs</span>
              )}
            </div>

            {/* Dire Captain */}
            <div
              data-winner={direWon ? 'dire' : undefined}
              className={cn(
                'flex min-w-0 items-center gap-3 flex-1 justify-end',
                direWon && 'ring-2 ring-inset ring-dire rounded-lg p-2',
              )}
            >
              {match.dire_captain ? (
                <PlayerPopover player={match.dire_captain} className="min-w-0">
                  <div className="flex min-w-0 flex-col-reverse items-center gap-1 text-center cursor-pointer sm:flex-row sm:gap-2 sm:text-right">
                    <div className="min-w-0 max-w-full">
                      <p
                        data-captain-name
                        className="break-words font-medium text-dire"
                      >
                        {DisplayName(match.dire_captain)}
                      </p>
                      <p className="text-xs text-muted-foreground">Dire</p>
                    </div>
                    <UserAvatar
                      user={match.dire_captain}
                      size="lg"
                      className="shrink-0"
                    />
                  </div>
                </PlayerPopover>
              ) : (
                <div className="text-muted-foreground">TBD</div>
              )}
            </div>
          </div>

          {/* Footer: Date + Actions */}
          <div className="flex flex-wrap items-center justify-between gap-2 mt-4 pt-3 border-t">
            <div className="flex items-center gap-4 text-sm text-muted-foreground">
              {match.date_played && (
                <div className="flex items-center gap-1">
                  <Calendar className="h-4 w-4" />
                  {format(new Date(match.date_played), 'MMM d, yyyy')}
                </div>
              )}
            </div>

            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowStats(true)}
              disabled={!hasSteamLink}
            >
              View Details
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Stats Modal */}
      {hasSteamLink && (
        <DotaMatchStatsModal
          open={showStats}
          onClose={() => setShowStats(false)}
          matchId={match.gameid}
        />
      )}
    </>
  );
};
