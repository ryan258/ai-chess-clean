# AI Chess Clean — v1 spec

**Product promise:** Watch two live AI models play chess and talk trash about the actual game. The board decides who won at chess; the viewer decides who won the banter.

Build this in `~/Projects/ai-chess-clean`. Use the original `~/Projects/ai-chess` as a behavioral reference only. Don't modify it, copy its credentials or game history, or reproduce its architecture by default.

## One-screen experience

1. The arena opens on a chessboard with two labeled model selectors, one per color. Start from one fixed, sharp mid-game position (see Pre-mortem decisions); no setup wizard.
2. Before **Start live match**, show the model names, move limit, and maximum number of provider requests, including retries. Nothing calls a provider before Start.
3. As the match runs, show whose turn it is, the latest accepted move, and that model's line beside it. Keep the transcript in order and distinguish model dialogue from status messages. Provide **Pause**, **Resume**, and **Stop**. All three must work with keyboard navigation.
4. At the end, report the board result (or why play stopped). Offer a separate optional banter vote: White, Black, Tie, or Unjudged. The vote never changes the chess result.
5. If live play is unavailable, offer one clearly labeled **Sample replay**. It uses no provider and is never presented as a live match.

## Rules that must survive the rewrite

- Alternate the two selected models. The chess rules engine, not the model, owns the position, legal moves, and game result. For each turn, request one move and one short line of banter, with the current position and recent moves as context. Treat both fields as untrusted data; render banter as text.
- Accept a legal move and its line together. Never advance the board on an illegal, malformed, stale, or duplicate response. Allow at most one retry per turn and charge it against the displayed cap; pause with a plain explanation if validation still fails.
- Start with a short default cap of six full moves (12 turns, up to 24 requests with one retry each). Provider errors pause play. Stop or pause prevents further dispatch; a late response may not silently advance the board after either action. Count every dispatched attempt, including failures, and do not exceed the preflight cap.
- Use normal chess outcomes when the game ends naturally. If the demo stops at its turn limit, label it **Move limit reached** rather than declaring a winner by material. This deliberately differs from the original arena's adjudication rule.
- Keep live provider credentials on the server. Use the user's existing local provider configuration only if available; don't put keys in the repo, browser, or logs. Starting the app and non-live tests make zero provider requests.

## Leave in the original for now

Tournaments, rankings, searchable archives, color-swapped comparisons, engine analysis, and advanced exports. Don't build persistence or migrate historical matches for v1. The in-session transcript and vote are enough to test the core loop.

## Acceptance checks

- With scripted provider replies, launch from the documented entry point, select two model IDs, and verify alternating legal moves, correctly paired banter, and a separate vote.
- Exercise illegal and malformed replies, provider failure, cap exhaustion, and a late response after pause or stop. Confirm the board stays correct and no extra request is sent. Verify sample replay and scripted tests stay offline.
- When the owner chooses to run a bounded live smoke test, verify at least one accepted move and line from each selected model. Report requests used, the observed result, and any failure. Don't count a scripted run as live verification.
- Compare the clean app and the original on the same task: opening the app and reaching the first live move with visible banter. Report the setup steps and time; don't claim an improvement without a side-by-side run.

## Decisions (2026-12-11 interview)

- **Stack:** Python 3.12+, FastAPI, python-chess, one HTML page with plain JS (no HTMX). Managed with uv.
- **Credentials:** OpenRouter key in this repo's own gitignored `.env`, created by the owner from `.env.example`. The app never writes it.
- **Model selectors:** full OpenRouter catalog, fetched only when the user clicks **Load models**. Startup stays at zero provider requests. The catalog fetch is not counted against the move-request cap.
- **Cost guard:** any model may be picked. Preflight shows a worst-case cost: catalog prices × a fixed per-request token ceiling (start ~300 output tokens; show the ceiling on screen).
- **Launch:** `./run` syncs deps if needed, starts the server, opens the browser.
- **Prompting:** every turn's prompt lists the legal moves. The single retry also states what failed.
- **Banter tone:** selector before Start, default Playful.
- **Move cap:** fixed at 6 full moves for v1 (12 turns, ≤24 requests). Not user-adjustable.
- **Live smoke test:** two cheap paid models, within the 24-request cap. Run only with owner go-ahead; models picked at run time.
- **Comparison check:** count setup steps for both apps and time only offline paths. No live calls. This narrows the acceptance check: it cannot claim a faster route to the first live move.
- **Git:** repo initialized, `.env` ignored. No commits without explicit owner instruction.

### Defaults (change if needed)

- Banter longer than ~280 chars is truncated, not rejected.
- A provider request over 45 s counts as a provider error and pauses play.
- The browser drives one turn per call; the server validates each reply against the current match state, so a reply arriving after Pause or Stop is discarded.
- Sample replay is a short scripted game with its own lines, labeled as not live.
- Root `AGENTS.md` carries the personal-tool operating intent.

## Pre-mortem decisions (2026-12-11)

Failure modes found, and the guard chosen for each:

1. **Board never decides anything** (6 full moves ≈ opening only). → Start every match from **one fixed, sharp, balanced mid-game FEN** where both sides have real tactics within 6 moves. Overrides "normal opening position". Cap stays fixed at 6.
2. **Banter ignores the game.** → Each prompt includes move facts (last move, captures, checks) and the opponent's last line. The live smoke test reports the share of lines that mention a piece, square, or move from this game; the owner judges quality.
3. **Many paid models can't play** (format drift, reasoning burns the token ceiling). → The catalog dropdown shows only models that support structured output; reasoning is disabled on requests.
4. **Resume after a failed turn breaks cap math.** → Resume gives that turn a fresh attempt + retry, charged against the remaining cap. If the cap runs out before turn 12, play ends labeled **Request cap reached** (distinct from Move limit reached).
5. **Cost estimate too low.** → Worst-case cost uses both input and output token ceilings; every request sets a hard `max_tokens`.
6. **Can't tell if the rebuild was worth it.** → Evidence: setup-step count + offline timing vs the original. Verdict: after the live smoke test, the owner says which app they'd launch next time.

## Review pass 2 (2026-12-11)

- **Pause during a request:** the button shows **Pausing…**; the in-flight reply is validated and applied (visibly), then play pauses. No retry or next turn is dispatched after Pause. **Stop** discards any late reply and logs "late reply discarded" in the transcript.
- **Sample replay:** always visible beside Start, always labeled not live. When `.env` has no OpenRouter key it becomes the primary button and Start is disabled with a plain reason. Key presence is checked server-side without a provider request. The replay starts from the same fixed mid-game position.

### Defaults added

- **Local spend guard:** server binds to 127.0.0.1 only. Match endpoints require a per-launch token embedded in the page and reject foreign `Origin` headers, so another website can't trigger paid requests.
- **Server-side validation of model IDs:** a match only starts with IDs that are in the filtered catalog; the cap is enforced on the server, not the browser.
- **Reasoning-only models** (reasoning can't be disabled) are excluded by the catalog filter.
- The same model may play both colors.
- **Accessibility:** the move list and transcript are real text (`aria-live="polite"`); the board is not the only source of state.
- **No persistence** (explicit project exception to the default "reliable saves" intent): a refresh loses the match. A **Copy transcript** button is the only export.
- Scripted tests inject a fake provider; no network access in tests.
