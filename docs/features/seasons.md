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

## Demo

<figure markdown="span">
  ![Season Organizer Demo](https://assets.kettle.sh/draftforge/gifs/season_organizer.gif){ width="400" }
  <figcaption>A league admin enables seasons, runs registration, confirms and corrects Bo3 results, and generates playoffs</figcaption>
</figure>

[:material-play-circle: Watch full demo video](https://assets.kettle.sh/draftforge/videos/season_organizer.webm)

Two captains side by side: captain A registers a team, proposes a new match time
that captain B accepts, then reports a 2-1 Bo3 result game by game, and captain B
acknowledges it.

| Captain A | Captain B |
|-----------|-----------|
| ![Season Captain A](https://assets.kettle.sh/draftforge/gifs/season_captain_a.gif) | ![Season Captain B](https://assets.kettle.sh/draftforge/gifs/season_captain_b.gif) |
| [:material-play-circle: Full Video](https://assets.kettle.sh/draftforge/videos/season_captain_a.webm) | [:material-play-circle: Full Video](https://assets.kettle.sh/draftforge/videos/season_captain_b.webm) |

The Steam match ids entered in these videos are made up.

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

## Running a season (league admins)

League admins see a **New season** button on the league's Seasons tab and a
**Manage** tab on every season page.

### Enabling seasons

Seasons are off for every league until someone turns them on. A league admin, or
an admin of the league's organization, opens **Edit League** on the league page
and switches on **Enable seasons**. The switch saves at once, without **Save
Changes**, and the league page gains its **Seasons** tab.

Switching seasons off again hides the tab and refuses any change to the league's
seasons. Nothing is deleted: switch them back on and every season is where you
left it.

### Creating a season

**New season** opens a form grouped into Basics, Dates, Roster, Format, Schedule
and Playoffs. Leave the name blank to get *Season N*. Every date and the weekly
match time are entered in the season's timezone, which starts as the league's
timezone; the form names it under each date. A new season starts as a draft and
opens on its Manage tab.

If the league has [templates](#season-templates), the form starts with a **Start
from** choice: one of the templates, or *Built-in defaults*. A line at the bottom
says whether the new season will send [Discord messages](#discord-messages).

Use **Edit season** on the Manage tab to change it later. What you can change
depends on the status:

| Status | Editable |
|---|---|
| Draft | Everything |
| Registration open | Everything, except the format once a team is approved |
| Registration closed, Regular season | Name, description and dates; the playoff size can only be lowered |
| Playoffs, Completed, Cancelled | Name, description and dates |

Locked fields are greyed out with the reason underneath.

### Season templates

A template holds the rules you reuse from season to season: roster sizes, MMR
caps, format, match length, points, tiebreakers, the weekly slot and its
timezone, the reschedule window, the playoffs and the
[Discord messages](#discord-messages). It never holds dates, a status, divisions,
teams or matches.

- **Templates** on the league's Seasons tab lists the league's templates. League
  admins can create, edit and delete them there.
- **Save as template** on a season's Manage tab makes a template from that season.
  Its message settings come along, and a switch decides whether seasons created
  from the template send messages.
- One template per league can be the **default**. New season starts from it
  unless you pick something else.

Creating a season copies the template's values. Editing or deleting a template
later never changes a season that already exists, and editing a season never
changes the template. A league can keep up to 50 templates, each with its own
name.

### Transitions

The Manage tab shows the current status and a button for each next step. Every
step asks for confirmation first.

| Button | From | What it does |
|---|---|---|
| Open registration | Draft, Registration closed | Publishes the season and lets captains register. Reopening is refused once matches exist |
| Close registration | Registration open | Stops new registrations. Pending teams stay pending |
| Start regular season | Registration closed | Needs a start date, no pending teams, at least two approved teams in each division with teams, and every roster within the size limits. Generates the schedule (or Swiss round 1) |
| Start playoffs | Regular season, with a playoff size | Needs every regular match finished (and every Swiss round played). Builds the bracket from the standings |
| Complete season | Regular season without playoffs, or Playoffs | Needs every match finished (with playoffs: the final decided) |
| Cancel season | Any open status after Draft | Cancels open matches; finished results stay. Cannot be undone |

If a step is refused, the reason and its code appear in a message.

### Divisions

Every season starts with one division, *Main*. Before the schedule exists you
can add divisions, rename them and move pending or approved teams between them
from the Manage tab. Once the regular season starts, divisions are fixed.

**Edit** on a division card changes its name and its own
[MMR caps](#mmr-caps). Leave a cap blank to use the season's value. Division
caps can be changed only while the season is a draft or registration is open;
the name stays editable until the schedule exists.

### Approvals

When teams are waiting for a decision, the Manage tab lists them under
**Approvals** (the Teams tab offers the same Approve and Reject actions). Each
pending team shows its team MMR total against the total cap that applies to it
(with *Over by N* when it is above), its highest member's MMR against the
maximum player MMR, and the players who are not yet league members: approving
the team makes them members. Click a team to see each member's MMR.

- **Approve** accepts the team. If it is above either MMR cap, you are told
  which cap and by how much, and asked to **Approve anyway** first.
- **Reject** asks for an optional reason, which the captain sees. The team's
  name becomes free for another team.

### MMR caps

A season can set two MMR caps. Both are optional and independent: set either,
both or neither in the **Roster** group of the season form.

| Cap | Rule |
|---|---|
| **Team MMR total cap** | The MMR of the team's players, added up, must not be above it. Substitutes do not count |
| **Maximum player MMR** | No one on the roster, players and substitutes alike, may have MMR above it |

A team exactly at a cap is allowed. Someone with no MMR counts as 0 toward the
total and never breaks the player cap; league admins see a **No MMR** badge on
them. The MMR used is the member's MMR in this league.

Each division can override either cap with its own value (see
[Divisions](#divisions)); a team uses its division's value where one is set and
the season's otherwise. Caps are fixed once registration closes.

The caps are checked when a team registers, when a member is added, when a
substitute is moved into the player role (including a captain change that
promotes a substitute), and when a team is approved. On roster changes, a change
is refused only if it creates a breach or makes one worse, so a team that is
already over a cap can still add a low-MMR substitute or move a player to
substitute. Moving someone into the player role checks only the team total,
since the player cap already applied to them as a substitute. The error says
which cap was broken.

League admins can approve a team that is over a cap with **Approve anyway**.
Because every roster change is checked, the approvals list shows an over-cap
team only after a cap edit, an MMR change (an MMR sync or an account merge), or
an admin override.

#### Who sees MMR

The MMR caps themselves are public. Individual MMR is not:

- **League staff and league admins** always see every member's MMR, the team
  total, the average and the numbers in a cap error.
- **Captains and other league viewers** see a member's MMR only if that member
  already belongs to the league, normally from an earlier approved team. They
  see the team total, the average and a cap error's number only when every
  player involved already belongs to the league. A first-season roster of new
  players therefore shows the captain no numbers, only the caps; a refused
  change then names the cap without the team's MMR.
- **Everyone else** sees no MMR.

## Discord messages

A season can send Discord messages to captains and players, and post its news in
a channel of the organization's Discord server. Every message links to the season
page; answering a proposal or a reported result still happens on the site.

League admins choose the messages with **Discord messages** on the season's
Manage tab, or in a [template](#season-templates). They can be changed until the
season is completed or cancelled. Switching seasons off for the league stops all of
them.

!!! note "Seasons that already existed stay off"
    Seasons created before this feature send nothing until a league admin turns
    the messages on. When a later version adds another message to captains or
    players, it stays off in seasons that are already past draft.

### What is sent

In a new season every message is switched on, but nothing is posted to a channel
until an admin picks one.

| Message | When | Who gets it | Starts as |
|---|---|---|---|
| **Captains need to act** | | | |
| Team approved | A league admin approves a team | Its captain | DM |
| Team rejected | A league admin rejects a team, with the reason if one was given | Its captain | DM |
| Result reported | A captain reports a result | The other captain | DM |
| New time proposed | A captain proposes another match time | The other captain | DM |
| **Updates** | | | |
| New time declined | The other captain declines the proposal | The captain who proposed it | DM |
| Match time changed | An accepted proposal or league staff move a match that already had a time | Both rosters, or captains only | DM to both rosters |
| Added to a roster | A captain or league admin adds someone, including when the team registers | That player | DM |
| Removed from a roster | A captain or league admin removes someone. Leaving a team yourself sends nothing | That player | DM |
| Match reminder | Before each match, and once for a match set too late for every chosen time | Both rosters, or captains only; also a channel | DM to both rosters, 24 hours before |
| **Channel posts** | | | |
| Registration open | Registration opens or reopens | The channel | Waiting for a channel |
| New matches | The round-robin schedule or a Swiss round is published | The channel | Waiting for a channel |
| Results | League staff confirm or enter a result, or a league admin corrects one | The channel | Waiting for a channel |
| Playoff bracket | The playoff bracket is created | The channel | Waiting for a channel |
| Champion | The season is completed with a champion. Without playoffs, each division's winner gets its own post | The channel | Waiting for a channel |

The person who caused a message does not get a DM about it. A roster includes
substitutes. Players who have left the organization get nothing.

A message is checked again just before it goes out. If it is no longer true, for
example because the proposal was withdrawn or the match was played, cancelled or
moved, it is not sent. A DM that could not be sent within 24 hours, or a channel
post within 6 hours, is dropped; a reminder is dropped much sooner.

### Changing a message

**Customize** opens the settings a message has:

- **Send to** (match time changed, match reminder): the whole roster or only the
  captains.
- **When** (match reminder): one to three of 24 hours, 3 hours, 1 hour and 15
  minutes before the match. Each time sends one reminder. If a match is set when
  several are due at once, only one goes out.
- **Send as** (match reminder): a DM, a channel post, or both.
- **Channel** and **Ping role** (match reminder and channel posts): see
  [Channels and roles](#channels-and-roles).
- **Your text** (every message): up to 500 characters that replace the opening
  sentence. The details and the link are always added below it.

Your text can contain these placeholders:

| Placeholder | Becomes | Available in |
|---|---|---|
| `{season}`, `{league}` | Their names | Every message |
| `{team}` | The team's name | Team approved and rejected, added to and removed from a roster |
| `{match}` | Both teams, such as *Radiant Five vs Dire Straits* | Result reported, the two proposal messages, match time changed, match reminder, results |
| `{match_time}` | The match time, shown in each reader's own timezone | The same messages as `{match}` |
| `{round}` | *Week 3*, or *Semifinals* in the playoffs | The same messages as `{match}`, and new matches |
| `{old_time}`, `{new_time}` | The time before the move and the time after it; for a proposal, the current and the proposed time | New time proposed, new time declined, match time changed |
| `{registration_closes}` | When registration closes | Registration open |
| `{result}` | The score, or the forfeit | Results |
| `{champion}` | The winning team's name | Champion |

Any other text in curly braces is refused. Mentions typed into your text or into
a team's name do not ping anyone; use **Ping role** instead.

### Channels and roles

Channel posts need an organization with a linked Discord server. Pick a **Default
channel** for the season, and give a message its own channel where you want
another one. Only text and announcement channels of the organization's server can
be chosen. A badge shows whether the bot can post there.

Each post can ping one role. The list offers only roles that Discord allows
anyone to mention. If a role is missing, switch on **Allow anyone to @mention
this role** for it in Discord. A post still goes out, without the ping, if its
role stops being mentionable.

Posts name teams, never players. A post that Discord refused or did not confirm
is listed under **Recent problems** at the top of the season's Discord messages.
An unconfirmed post is never sent again, so that nothing is posted twice.

### Muting updates

Members can switch off the *Updates* messages on a season's Overview tab, under
**Discord messages from this organization's seasons**. The choice covers every
season in that organization. The card also names the messages that are always
sent: the captains' messages in the first group. It appears only to signed-in
viewers, in leagues that belong to an organization.

### Limits

So that nobody can be flooded, within any 24 hours:

- a player gets at most three *added to a roster* and three *removed from a
  roster* messages from one season;
- one captain's roster changes send at most twice the season's maximum roster
  size in messages. League admins' changes do not count toward this limit;
- once a team has withdrawn three proposals for a match, its further proposals
  for that match are not announced;
- once the captains have moved a match three times, their further moves are not
  posted to the channel and ping no role. Players get a DM about the new time only
  after it has stood for two hours, or for half the time left until the match if
  that is shorter. Moves by league staff do not count and are always announced at
  once.

The change itself always goes through; only the message is left out or held back.

## Playing in a season (captains and players)

### Registering a team

While a season's registration is open, members of the league's organization
see **Register team** on the season's row in the Seasons tab and on its Overview
tab. The person who registers becomes the team's captain and its first player;
the captain cannot be removed from the roster.

1. Give the team a name. Names must be unique within the season.
2. Add members with the member picker and choose each one's role: player or
   substitute. Everyone on the roster must be an active member of the
   organization, and nobody can be on two teams in the same season.
3. Select **Register**. The team is *pending* until a league admin approves it.

The picker searches the organization's members by name. If the organization
keeps its member list private, the picker asks for a member's **exact Discord
username** instead: type it and press Enter (or select **Look up**). Exact
lookups are rate limited, so the picker never looks a name up while you type.

The dialog shows how many people are on the roster against the season's roster
size. Picker results show a member's MMR only to people who can already see it
(see [Who sees MMR](#who-sees-mmr)). If the roster breaks one of the season's
[MMR caps](#mmr-caps), **Register** is refused with a message naming the cap.

### Rosters and roster lock

A captain edits the team from the **Your team** card on the Overview tab:
rename the team, add members, remove them, or switch someone between player and
substitute. The captain is always a player.

Each member's MMR is shown next to their name, with the team's MMR total
against the total cap, the average, and the maximum player MMR below the
roster, as far as you can see them (see [Who sees MMR](#who-sees-mmr)). A change
that would break an MMR cap is refused with a message saying which cap.

Changing an **approved** team (a rename or any roster change) sends it back to
*pending*, so a league admin reviews the new roster. The captain is asked to
confirm before the change is made.

Rosters lock at the season's roster lock time, or when the regular season
starts, whichever comes first. After that the card shows **Roster locked** and
only league admins can change the roster.

### Withdrawing and leaving

- **Withdraw team** (captain): available while the roster is unlocked. Every
  member leaves the team and it cannot be reopened; to play, register a new
  team. League admins can withdraw a team at any point of the season.
- **Leave team** (players and substitutes): available until the regular season
  starts, even after roster lock, so nobody is stuck on a team they were added
  to. Leaving an approved team sends it back to *pending*. The captain cannot
  leave; a league admin must make someone else captain first.

## Results and match times

Each match card on the Schedule and Playoffs tabs shows the buttons you can use on
that match, and only those. A button that is missing means the action is not open
to you right now, for example because the match time has not arrived yet.

### Reporting results

Once a match's time has arrived, either captain can select **Report result**. The
dialog has one row per game: pick the winner of each game and, if you have it,
paste the game's Steam match id. Enter the games in the order they were played,
and stop when the match is decided: a Bo3 that ends 2-0 has two rows, not three. A
Bo2 always has two games and can end 1-1.

A reported match shows its score as *Reported*. It does not count in the
standings until league staff confirm it.

The other captain sees the report on the match card and answers it:

- **Acknowledge:** the score is right.
- **Dispute:** the score is wrong. Say why; staff read the reason before they
  decide.

Reporting a match also clears any open proposal to move it.

### Confirmation and disputes

League staff and league admins see **Reported**, a queue of every match waiting
for them, at the top of the Schedule tab, and the same buttons on each reported
match card:

- **Confirm** accepts the reported score. The dialog says whether the opponent
  acknowledged the report, disputed it (with their reason) or has not answered.
  You can confirm without an answer.
- **Reject report** throws the report away. The match goes back to scheduled and
  the captains can report again.
- **Set result** enters the result yourself instead.

Staff can also use **Set result** on any scheduled match without waiting for a
report. In the regular season the outcome can be the games, a **forfeit** by one
team, or a **double forfeit**; playoff matches always need the games.

Staff never act on a match involving a team they play for. That match shows them
no staff buttons, and another staff member or a league admin has to handle it.
League admins are the exception.

Once a match is completed or forfeited, only league admins can change it, with
**Correct result**. Regular-season results can be corrected while the regular
season lasts.

### Cancelling a match

League admins can **Cancel match** on a scheduled regular-season match that will
not be played. A reason is required (up to 500 characters) and is kept in the
season's history. A cancelled match counts for neither team. Playoff matches
cannot be cancelled; staff enter their result instead.

### Rescheduling

Every match starts at the season's weekly slot for its week. If both teams want
to play at another time:

1. Either captain selects **Propose new time** before the match starts and picks a
   time. The dialog shows the allowed window: the default slot plus or minus the
   season's reschedule window (3 days unless the admins changed it), and at least
   an hour from now. Times are in the season's timezone.
2. The other captain sees the proposal on the match card and selects **Accept
   time** or **Decline**. Accepting moves the match.
3. Until then, the proposing captain can **Withdraw proposal**.

A match has at most one open proposal at a time. The window always counts from
the original weekly slot, so moving a match twice does not let it drift further.

League staff can **Set time** on any scheduled match, to any time, with no
window and no agreement needed. Doing so clears an open proposal.

### Generating Swiss rounds

In a Swiss season only round 1 exists when the regular season starts. Each later
round is paired from the standings, so it can only be made once the round before
it is finished.

When every match of the current round is completed, forfeited or cancelled, league
admins select **Generate round n** on the Schedule or Manage tab (for example
**Generate round 3**). Until then the button is disabled. The new round pairs
teams with similar records who have not met yet, gives a bye where the count is
odd, and is scheduled on the next weekly slot. The button disappears once the
season's last Swiss round exists.

### Playoff results

Playoff matches are reported, confirmed and rescheduled like regular-season
matches, with two differences:

- They always have a winner. Playoff matches are best of 1, 3 or 5, so a draw is
  impossible.
- The winner moves on at once into the next round's match, which then shows both
  teams. The other team is out.

A playoff result can be corrected only until the next match has been played or
reported. When the final has a winner, a league admin selects **Complete season**
on the Manage tab and the winner becomes the season's champion.
