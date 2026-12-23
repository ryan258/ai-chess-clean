# AI Chess Clean

Watch two live AI models play chess and talk trash about the actual game. The board decides the chess; you decide the banter. Every move gets a plain-English caption, so it doubles as a comic way to learn chess.

```bash
./run
```

Opens http://127.0.0.1:8010 (`PORT=8020 ./run` to change it, `NO_BROWSER=1 ./run` to skip opening a tab). With no `.env`, live play is off and **Sample replay** works offline.

## Live match

1. `cp .env.example .env` and paste your OpenRouter key. You can also set `DEFAULT_WHITE_MODEL`, `DEFAULT_BLACK_MODEL`, and `DEFAULT_COMMENTATOR_MODEL` in `.env` to prefill Match setup.
2. `./run`, then click a model field. The first click loads the qualifying models (structured replies, reasoning can be turned off); type to filter, arrows and Enter to pick.
3. Open **Match setup** if you want to change the start position (sharp mid-game by default, or the standard opening), the move limit (1–50 full moves, default 6), a banter tone per side (a 42-tone library in the White and Black setup dropdowns, plus editable custom character instructions per side), an optional AI **Commentator** model with 8 broadcaster personalities, editable broadcaster prompt, and 4 frequency modes (`every`, `big`, `quiet`, `off`), or the voices (White, Black, and Commentator). The summary line shows the models, start, moves, maximum requests and worst-case cost. Every prompt also carries full chronological move history, the last 6 lines of dialogue for callbacks, and an engine-written strategy brief (king pressure, hanging pieces, available captures and checks, what the last move threatens, and pawn cracks) so the models pick better moves and joke about what really happened. Lines are one punch of 12 words or fewer; the captions do the teaching.
4. **Start live match**. With models prefilled from `.env`, Start loads the model list itself; if they are paid, it shows the worst-case cost and waits for a second press. Controls sit under the board: **Pause**, **Resume**, **Stop**, **New match**.

Each match makes at most 4 player requests per full move (one attempt plus one retry per turn), so 24 at the default limit. When a **Commentator** model is selected, each spoken move makes at most 1 extra broadcaster request (falling back to deterministic engine-fact templates if unset or on failure). An illegal or malformed player reply is retried once, then play pauses; provider errors pause too. Starting the app and running the tests make zero provider requests.

## Toggles

- **Spectator mode:** reads each line and broadcast commentary aloud with HeyGen Voice Turbo (free, via OpenRouter), one line at a time so the sides never talk over each other. Pick a voice for White, Black, and Commentator in Match setup. If a voice request fails, or during Sample replay, the browser's own voice is used.
- **Auto-resume:** retries automatically after an invalid-reply or provider-error pause (1.2 s and 5 s later). It never undoes your own Pause (including pressing Pause during an auto-resume wait), and the request cap still holds.

Choices (toggles, move limit, start position, voices) are remembered in the browser.

## After the match

The result card shows the chess result, the moment of the match (the biggest capture, mate, or check), a separate banter vote (White, Black, Tie, Unjudged) that never changes the result, and **Copy transcript**. When a match ends at the move limit, you can continue it for 1–25 extra full moves; the Continue row previews the added requests, commentator calls, and worst-case cost before you commit. You can also scrub through move history on the board and see captured pieces with material advantage (`+N`). Every line also carries an engine fact-check stamp (TRUE, CAUGHT LYING, or UNCHECKED) next to its caption—checking explicit board claims only and leaving threats, plans, questions, idioms, earlier moves, and own-piece references UNCHECKED.

To share a match, press **Watch Fight Night**: it plays the match as a vertical 1080×1920 fight video under a minute (health bars, knockouts, lies called as low blows, voices in live matches) and records it as it plays. Then **Save video** and **Copy title**. Leave the tab in front while it plays. **Save fight poster** downloads the ending as a PNG. **Rematch, colors swapped** starts the same pairing again with colors exchanged. Nothing is saved across restarts: exports are downloads you choose to make, not an archive.

## Tests

```bash
uv run pytest -q
```

Spec and decisions: [spec.md](spec.md). Status and open items: [roadmap.md](roadmap.md).
