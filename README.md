# AI Chess Clean

Watch two live AI models play chess and talk trash about the actual game. The board decides the chess; you decide the banter. Every move gets a plain-English caption, so it doubles as a comic way to learn chess.

```bash
./run
```

Opens http://127.0.0.1:8010 (`PORT=8020 ./run` to change it, `NO_BROWSER=1 ./run` to skip opening a tab). With no `.env`, live play is off and **Sample replay** works offline.

## Live match

1. `cp .env.example .env` and paste your OpenRouter key.
2. `./run`, then click a model field. The first click loads the qualifying models (structured replies, reasoning can be turned off); type to filter, arrows and Enter to pick.
3. Open **Match setup** if you want to change the start position (sharp mid-game by default, or the standard opening), the move limit (1–50 full moves, default 6), a banter tone per side (an 18-tone library in the White and Black setup dropdowns, from Playful and Coach to Grandmaster, Pirate Captain, and Movie Villain, so each voice and model pairing can keep its own persona), or the voices. The summary line shows the models, start, moves, maximum requests and worst-case cost. Every prompt also carries an engine-written strategy brief (king pressure, hanging pieces, available captures and checks, what the last move threatens, and pawn cracks) so the jokes can aim at the actual plan, blunder, or threat and teach one chess idea while they land.
4. **Start live match**. Controls sit under the board: **Pause**, **Resume**, **Stop**, **New match**.

Each match makes at most 4 requests per full move (one attempt plus one retry per turn), so 24 at the default limit. An illegal or malformed reply is retried once, then play pauses; provider errors pause too. Starting the app and running the tests make zero provider requests.

## Toggles

- **Spectator mode:** reads each line aloud with HeyGen Voice Turbo (free, via OpenRouter), one line at a time so the sides never talk over each other. Pick a voice per side in Match setup. If a voice request fails, or during Sample replay, the browser's own voice is used.
- **Auto-resume:** retries automatically after an invalid-reply or provider-error pause (1.2 s and 5 s later). It never undoes your own Pause, and the request cap still holds.

Choices (toggles, move limit, start position, voices) are remembered in the browser.

## After the match

The result card shows the chess result, the moment of the match (the biggest capture, mate, or check), a separate banter vote (White, Black, Tie, Unjudged) that never changes the result, and **Copy transcript**. Every line also carries an engine fact-check stamp (TRUE, CAUGHT LYING, or UNCHECKED) next to its caption.

To share a match, use **Export clip** (a vertical captioned WebM replay with the Spectator voices for live matches, timed captions for the silent sample) or **Export share card** (a vertical PNG with the final board, the moment of the match, and a "Vote in comments" prompt). **Rematch, colors swapped** starts the same pairing again with colors exchanged. Nothing is saved across restarts: exports are downloads you choose to make, not an archive.

## Tests

```bash
uv run pytest -q
```

Spec and decisions: [spec.md](spec.md). Status and open items: [roadmap.md](roadmap.md).
