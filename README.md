# ballsdex-rep

A reputation system for [Ballsdex](https://github.com/Ballsdex-Team/BallsDex-DiscordBot) v3. Players
give each other reputation points, climb through a ladder of playful ranks, team up in parties, and
compete on two leaderboards.

## Commands

- `/rep check [user]` — check your own or another player's reputation and rank.
- `/rep lcheck` — show the top players on the reputation leaderboard.
- `/rep add <target> [amount]` — give reputation to another player (also nudges your own up a little).
- `/rep remove <target> [amount]` — dock reputation from another player.
- `/rep increment <amount> <target> [op]` — staff only: directly add/set/multiply/exponentiate a player's
  score, up to 2,000,000,000 either way.

Every score maps to a flavour rank, from "disgustingly awful..." all the way up to
"SHATTERINGLY PHENOMENAL!".

### Parties

- `/rep party create <name>` — found a party, and lead it.
- `/rep party invite <user>` — invite someone in the same server to the party you lead.
- `/rep party join` — see the invites you have, and accept or decline them.
- `/rep party leave` — leave your party.
- `/rep party remove <user>` — remove a member from the party you lead, or take back an invite.
- `/rep party transfer <user>` — hand the party you lead over to another member.
- `/rep party disband` — end the party you lead. Asks first.
- `/rep party show [name]` — show your party, or another one: its members, their ratings and its score.
- `/rep party leaderboard` — show the top parties.

## How parties work

A party has a name, a leader and up to 8 members. A player is in one party at most.

**Score.** A party's score is how far its members' ratings are from the 200 everybody starts with, added
up. Someone rated 260 adds 60, someone at 150 takes 50 away, and someone nobody has rated yet changes
nothing, like someone at exactly 200. So a party gets nothing for just having members, and its score can
go below 0. `/rep party show` has what each member adds or takes away behind their rating. The score is
worked out whenever it is shown. Parties without a single rated member aren't on the leaderboard, and
when two are level, the older one goes first.

**Rating each other.** Members of the same party can't use `/rep add` or `/rep remove` on each other.
`/rep add` raises both players, so a party could otherwise push up its own score. Ratings from before
someone joined still count.

**Invites.** Only the invited player can answer one, with its buttons or with `/rep party join`, for 24
hours. Both keep working after a restart. So that nobody is pestered:

- A party has one open invite per player at a time, and a player gets 10 invites a day at most, from
  everybody together.
- A leader has to wait 15 minutes before inviting the same player again. If the player declined, both the
  leader and the party have to wait until that invite would have run out.
- Players who blocked each other with `/player block` can't invite one another, and an invite only pings
  players who allow mentions in `/player settings`.

**Leaving.** When the leader leaves, whoever has been in the party longest leads it. When the last member
leaves, the party is gone. The same goes for players who delete their Ballsdex data.

**Names** are 2 to 32 characters long: letters and numbers of any language, spaces, and `' - ! ? &`. Two
parties can't have the same name, whatever the capitals. Staff can rename or delete a party under
**Parties** in the admin panel.

## Installation

Add this to your instance's `config/extra.toml`:

```toml
[[ballsdex.packages]]
location = "git+https://github.com/OLi51/ballsdex-rep.git@v1.1.0"
path = "rep"
enabled = true
```

Then `docker compose build` and run migrations as usual (they run automatically on `docker compose up`).

### Upgrading to 1.1

Change the tag to `v1.1.0`, then build and start as above. The migration only adds the tables for parties.
Reputation, settings and the commands you had stay as they are.

## Configuration

Nothing is required to start. Optionally, set a Discord webhook URL under **Rep settings** in the admin
panel to log every reputation change (who changed whose score, and by how much), and every party
that players found or end with a command.

Reputation is stored in a proper `Reputation` table, viewable and editable from the admin panel.

## Tests

`python -m unittest tests.test_names` in this folder checks the rules for names, and needs nothing installed.

## License

MIT, see `LICENSE`.
