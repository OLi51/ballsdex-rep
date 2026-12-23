# ballsdex-rep

A reputation system for [Ballsdex](https://github.com/Ballsdex-Team/BallsDex-DiscordBot) v3. Players
give each other reputation points, climb through a ladder of playful ranks, and compete on a
leaderboard.

## Commands

- `/rep check [user]` — check your own or another player's reputation and rank.
- `/rep lcheck` — show the top players on the reputation leaderboard.
- `/rep add <target> [amount]` — give reputation to another player (also nudges your own up a little).
- `/rep remove <target> [amount]` — dock reputation from another player.
- `/rep increment <amount> <target> [op]` — staff only: directly add/set/multiply/exponentiate a player's
  score, up to 2,000,000,000 either way.

Every score maps to a flavour rank, from "disgustingly awful..." all the way up to
"SHATTERINGLY PHENOMENAL!".

## Installation

Put this folder in your instance's `extra/` folder, as `extra/ballsdex-rep`, and add this to
`config/extra.toml`:

```toml
[[ballsdex.packages]]
location = "/code/extra/ballsdex-rep"
path = "rep"
enabled = true
```

Then `docker compose build` and run migrations as usual (they run automatically on `docker compose up`).

## Configuration

Nothing is required to start. Optionally, set a Discord webhook URL under **Rep settings** in the admin
panel to log every reputation change (who changed whose score, and by how much).

Reputation is stored in a proper `Reputation` table, viewable and editable from the admin panel.

## License

MIT, see `LICENSE`.
