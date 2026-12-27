import { Alert, AlertDescription } from '~/components/ui/alert';
import type { GameType, TournamentType } from '~/index'; // Adjust the import path as necessary

export default function TeamsTab({
  tournament,
}: {
  tournament: TournamentType;
}) {
  if (!tournament || !tournament.teams || tournament.teams.length === 0) {
    return (
      <div className="flex justify-center items-center h-screen">
        <Alert className="w-auto">
          <AlertDescription>
            No teams available for this tournament.
          </AlertDescription>
        </Alert>
      </div>
    );
  }
  return (
    <ul>
      {tournament.teams.map((game: GameType) => (
        <li
          key={game.pk}
          className="relative rounded-md p-3 text-sm/6 transition hover:bg-white/5"
        >
          <a href="#" className="font-semibold text-foreground-strong">
            <span className="absolute inset-0" />
            {game.teams}
          </a>
          <ul
            className="flex gap-2 text-foreground-strong/50"
            aria-hidden="true"
          >
            <li>Played on: {game.date_played}</li>
            <li>Winning Team: {game.winning_team}</li>
            <li aria-hidden="true">&middot;</li>
          </ul>
        </li>
      ))}
    </ul>
  );
}
