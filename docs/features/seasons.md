---
search:
  exclude: true
---

# League Seasons

A season is a long team competition inside a league: teams register, play one
match a week through a regular season, and the best teams finish in a playoff.
League admins switch seasons on per league; a league with seasons enabled shows a
**Seasons** tab next to Info, Tournaments and Matches.

Each season page has five tabs:

- **Overview:** key dates, the rules summary and, for a player on a team, their
  own team card.
- **Teams:** every registered team with its captain, player count and status.
  Click a team to see its roster. Rosters of organizations with a private member
  list show "Roster is private" to viewers outside the organization.
- **Schedule:** the regular-season matches, grouped by week.
- **Standings:** one table per division.
- **Playoffs:** the single-elimination bracket, once it exists.

Everything on these tabs is public. Draft seasons are visible only to league
admins.

## Words used here

| Word | Meaning |
|---|---|
| Season | One competition in a league, numbered Season 1, Season 2, ... |
| Division | A group of teams that play each other. Every season has a default division, Main |
| Match | A best-of-N meeting between two teams (Bo1, Bo2 or Bo3) |
| Game | One game of Dota inside a match |

## Lifecycle

| Status | What happens |
|---|---|
| Draft | Admins prepare the season. Nobody else sees it |
| Registration open | Captains register teams; admins approve or reject them |
| Registration closed | No new teams; admins finish approvals |
| Regular season | The schedule exists and matches are played week by week |
| Playoffs | The top teams play a single-elimination bracket |
| Completed | Final standings and the champion are fixed |
| Cancelled | The season stopped early. Played results stay; open matches are cancelled |

## Formats

- **Round robin:** every team in a division plays every other team once. With
  an odd number of teams, one team has a bye each week.
- **Double round robin:** the same, twice, with sides swapped in the second half.
- **Swiss:** a fixed number of rounds. Each round pairs teams with similar
  records who have not met yet. The next round is generated once every match of
  the current round is finished. With an odd number of teams, the team with the
  fewest byes among the lowest-ranked gets the bye.

## Matches and the weekly slot

Every season has a weekly match slot, a weekday and time in the season's
timezone (copied from the league), for example *Sunday 19:00 America/New_York*.
Week 1 is the first slot on or after the season start, and week *n* is *n-1*
weeks later. Match times on the site are shown in your own local time; hover or
focus a time to see it in the league's timezone.

Matches are best of 1, 2 or 3. A Bo2 match can end 1-1, which is a draw.

## Standings and tiebreakers

Each match adds to a team's record:

- **Points.** Either *game points* (one point per game won, the default) or
  *3 / 1 / 0* (3 for a match win, 1 for a draw, 0 for a loss).
- **Bye:** counts as a match win with a sweep (2-0 in a Bo2 or Bo3, 1-0 in a
  Bo1). A bye counts once its week has started.
- **Forfeit:** the opponent wins with a sweep; the forfeiting team loses 0 to
  the sweep.
- **Double forfeit:** a played match lost by both teams, 0-0 in games, no points
  for either team.
- **Withdrawal:** a team that withdraws keeps its row (marked *Withdrawn*) and is
  ranked below every active team. Its remaining matches become forfeits that
  count for its opponents as their weeks open.

Ties are broken in the season's tiebreaker order, shown under each standings
table. The default order is:

1. **Head-to-head:** points from the matches between the tied teams only, used
   only if every pair of them has met.
2. **Game difference:** games won minus games lost.
3. **Buchholz** (Swiss) or **Sonneborn-Berger** (round robin):
    - Buchholz is the sum of your opponents' points. Each bye you received counts
      as a virtual opponent with your own points, so a bye does not cost you this
      tiebreaker.
    - Sonneborn-Berger adds the points of every opponent you beat, and half the
      points of every opponent you drew.
4. **Coin flip:** a fixed, reproducible draw, so the order is never left open.

Whenever a tiebreaker splits a tied group, any teams still tied start again from
the first tiebreaker.

## Playoffs

A season can send its top 2, 4 or 8 teams to a single-elimination playoff. Seeds
come from the final standings and the bracket pairs 1 against the lowest seed
(for 8 teams: 1v8, 4v5, 2v7, 3v6). Playoff matches are best of 1, 3 or 5, one
round per week after the regular season. A team that withdraws during the
playoffs forfeits its next match and its opponent advances.
