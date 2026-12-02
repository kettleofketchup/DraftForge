# Tournament Brackets

The bracket system provides flexible tournament structure options for organizing competitive matches. Multiple formats are supported to accommodate different tournament sizes and styles.

<figure markdown="span">
  ![Bracket](https://assets.kettle.sh/draftforge/site_snapshots/bracket.png){ width="600" }
  <figcaption>Double elimination bracket with winners and losers brackets</figcaption>
</figure>

## Bracket Formats

### Single Elimination

Traditional knockout format where one loss eliminates a team.

**Structure:**
```
Round 1          Quarterfinals    Semifinals       Finals
Team 1 ─┐
        ├─ Winner ─┐
Team 8 ─┘          │
                   ├─ Winner ─┐
Team 4 ─┐          │          │
        ├─ Winner ─┘          │
Team 5 ─┘                     ├─ Champion
                              │
Team 3 ─┐                     │
        ├─ Winner ─┐          │
Team 6 ─┘          │          │
                   ├─ Winner ─┘
Team 2 ─┐          │
        ├─ Winner ─┘
Team 7 ─┘
```

**Characteristics:**

- Fast tournament completion
- High stakes per match
- Clear winner determination
- Best for larger team counts

### Double Elimination

Teams must lose twice to be eliminated, featuring upper and lower brackets.

**Structure:**

- **Upper Bracket**: Winners continue; losers drop to lower bracket
- **Lower Bracket**: One more loss means elimination
- **Grand Finals**: Upper bracket winner vs lower bracket winner

**Characteristics:**

- More forgiving - teams get a second chance
- Longer tournament duration
- More matches for spectators
- True skill determination

### Round Robin

Every team plays against every other team.

**Structure:**
```
         Team A  Team B  Team C  Team D
Team A     -      W       L       W
Team B     L      -       W       W
Team C     W      L       -       L
Team D     L      L       W       -
```

**Characteristics:**

- All teams play equal number of matches
- Points-based standings
- Best for league-style play
- Can feed into playoff brackets

## Bracket Visualization

![Bracket View](https://assets.kettle.sh/draftforge/site_snapshots/bracket.png)

<!-- TODO: Add animated bracket demo GIF -->

## Features

### Automatic Bracket Generation

- Seeding based on team rankings or random assignment
- Bye handling for non-power-of-2 team counts
- Automatic match scheduling

### Match Management

- Score reporting by admins or team captains
- Match status tracking (pending, in-progress, completed)
- Winner advancement to next round

### Team Placement

A team's `placement` is set when a result knocks it out of the bracket. The
rules (`backend/tournament/services/bracket_placement.py`):

| Bracket | Placement |
|---------|-----------|
| Grand finals | Winner 1st, loser 2nd |
| Losers bracket | Losers final 3rd, the two rounds before it 4th, earlier rounds 5th and lower |
| Single elimination | Final: winner 1st, loser 2nd. A loser `k` rounds before the final places `2^k + 1`: semi-finals 3rd, quarter-finals 5th, round of 16 9th |
| Swiss | No placement (no elimination) |

Tied teams share the top of their range (both semi-final losers are 3rd).

Placements follow every way a result is entered: the match modal, the bracket
toolbar's Save, and a linked or unlinked Steam match. Changing or clearing a
result clears placements that no longer hold. A placement staff set by hand
stays until a result change moves that team.

### Live Updates

- Real-time bracket updates via WebSocket
- Spectator view for tournament followers
- Match result notifications

## Game lineups

A game's **lineup** records its two intended teams. Once locked, it does not follow
later roster, captain or team-name changes. The two sides are recorded together as
one numbered version, each side pointing at a
[recorded team state](team-management.md#recorded-team-states).

### When a lineup is locked

| What happens | Lineup |
|--------------|--------|
| Teams assigned, game pending | Live preview: the game shows the current teams and nothing is recorded |
| Staff choose **Lock lineup** | Version 1 is recorded from both teams' current states |
| A lobby is created | Locked before invitations go out, so the invitation and the lineup agree |
| The game goes live without a lock | Locked at game start |
| A result is entered for a game that never went live | Locked at result, marked as not proof that the players played |
| Result cleared, Steam match unlinked, lobby abandoned | The lock is kept; nothing is re-recorded |
| A bye or a game with one team | Marked as having no complete lineup; no two-sided version is invented |

A later match only holds the teams that earlier results moved into it. When staff
clear or change an earlier result, its team is taken back out of a later match that is
still pending, and that match's lock is released so it shows a live preview again. The
released version stays in the history and the next lock follows it. If the later match
is already live or completed, the earlier result cannot be cleared or changed
(`409 downstream_match_live` or `409 downstream_match_completed`, with
`details.downstream_game_id`); finish that match and clear its result first.

A lineup records who was **meant** to play. Who actually played stays on the linked
Steam match. When Steam links a result, it compares the match players with the locked
lineup's players, not today's roster, and a mismatch is left for manual resolution
rather than guessed from current teams.

### Corrections

Changing a locked lineup needs a correction. Staff open the match details dialog and
choose **Correct lineup**, give a reason (up to 500 characters) and
optionally pick different teams. A correction with no team change records both teams'
current states again. Each correction adds a new version; earlier versions stay in the
history. Corrections:

- need tournament staff; a captain's roster permissions are not enough;
- are refused (`409 stale_lineup_version`) if someone else changed the lineup since it
  was loaded; the dialog says "This lineup changed since you opened it", reloads the
  current version and asks staff to review it and submit again;
- need the result cleared first when they change a team (`lineup_result_must_be_unset`);
- are refused (`lineup_active_lobby`) while an open lobby already past its pregame
  stage uses the old lineup; close the lobby first;
- are refused (`409 lineup_herodraft_in_progress`) while the game's hero draft is under
  way, and reset a hero draft that has not started if the correction changes a side's
  captain.

Saving the bracket (for example after **Regenerate bracket**) counts as a staff
correction for every locked game whose teams it changes: it adds a **Bracket save**
version for the new teams. If it leaves a side empty, no version is added: the lock is
released, and a live or completed game is marked as having no complete lineup. The
open-lobby and hero-draft refusals above still apply.

**Lock lineup** and **Correct lineup** are disabled while the bracket has unsaved edits.

### Viewing lineups

Match cards and bracket nodes use the locked sides rather than today's assigned
teams. People's names and avatars remain current. In the match details dialog,
**Lineup history** lists every version you may read with its number,
kind and time; selecting one shows that version's two teams and adds `?lineup_revision=<revision id>` to the URL. **View active
lineup** goes back to the current version. The reason and the staff member are only
shown to staff of the organization the lineup was recorded under.

Games that were already live or completed before lineup history existed show
**Current teams** with the note "Teams shown are current, not as played." Staff can
record their lineup now with a correction; nothing is locked for them automatically.

## Data Models

### Bracket

| Field | Type | Description |
|-------|------|-------------|
| `tournament` | ForeignKey | Associated tournament |
| `bracket_type` | CharField | `single`, `double`, or `round_robin` |
| `created_at` | DateTime | When bracket was generated |

### Match

| Field | Type | Description |
|-------|------|-------------|
| `bracket` | ForeignKey | Parent bracket |
| `round` | Integer | Round number (1, 2, 3...) |
| `match_number` | Integer | Match position in round |
| `team1` | ForeignKey | First team (null for bye) |
| `team2` | ForeignKey | Second team (null for bye) |
| `winner` | ForeignKey | Winning team (null until complete) |
| `team1_score` | Integer | Team 1's score |
| `team2_score` | Integer | Team 2's score |
| `status` | CharField | `pending`, `in_progress`, `completed` |

## API Endpoints

### Generate Bracket

```
POST /api/tournaments/{id}/bracket/generate/
```

**Request:**
```json
{
  "bracket_type": "single",
  "seeding": "ranked"
}
```

### Report Match Result

```
POST /api/matches/{id}/report/
```

**Request:**
```json
{
  "team1_score": 2,
  "team2_score": 1
}
```

### Get Bracket State

```
GET /api/tournaments/{id}/bracket/
```

**Response:**
```json
{
  "bracket_type": "single",
  "rounds": [
    {
      "round_number": 1,
      "matches": [
        {
          "id": 1,
          "team1": {"id": 1, "name": "Alpha"},
          "team2": {"id": 8, "name": "Omega"},
          "winner": null,
          "status": "pending"
        }
      ]
    }
  ]
}
```

## Frontend Components

### BracketView

Interactive bracket visualization:

- Zoomable and pannable bracket display
- Click matches for details
- Real-time updates
- Mobile-responsive layout

### MatchCard

Individual match display:

- Team names and logos
- Score display
- Match status indicator
- Report result button (for admins)

## Implementation Notes

### Seeding Options

| Option | Description |
|--------|-------------|
| `ranked` | Teams ordered by rating/seed |
| `random` | Random bracket placement |
| `manual` | Admin assigns positions |

### Bye Handling

When team count isn't a power of 2:

1. Calculate byes needed: `next_power_of_2 - team_count`
2. Assign byes to top seeds
3. Bye teams advance automatically to round 2
