# AI Chess Clean — v1 spec

**Status (2026-12-11):** v1 is built, offline-tested, and live-tested. Acceptance status and open items: [roadmap.md](roadmap.md). The dated sections after *Acceptance checks* record later decisions; where they differ from the original wording above, the later section wins, and the lines above have been updated to match.

**Product promise:** Watch two live AI models play chess and talk trash about the actual game. The board decides who won at chess; the viewer decides who won the banter.

Build this in `~/Projects/ai-chess-clean`. Use the original `~/Projects/ai-chess` as a behavioral reference only. Don't modify it, copy its credentials or game history, or reproduce its architecture by default.

## One-screen experience

1. The arena opens on a chessboard with two labeled model selectors, one per color. Start from the position chosen in Match setup: a sharp mid-game position (default) or the standard opening. No setup wizard.
2. Before **Start live match**, show the model names, move limit, and maximum number of provider requests, including retries. Nothing calls a provider before Start.
3. As the match runs, show whose turn it is, the latest accepted move, and that model's line beside it. Keep the transcript in order and distinguish model dialogue from status messages. Provide **Pause**, **Resume**, and **Stop**. All three must work with keyboard navigation.
4. At the end, report the board result (or why play stopped). Offer a separate optional banter vote: White, Black, Tie, or Unjudged. The vote never changes the chess result.
5. If live play is unavailable, offer one clearly labeled **Sample replay**. It uses no provider and is never presented as a live match.

## Rules that must survive the rewrite

- Alternate the two selected models. The chess rules engine, not the model, owns the position, legal moves, and game result. For each turn, request one move and one short line of banter, with the current position and recent moves as context. Treat both fields as untrusted data; render banter as text.
- Accept a legal move and its line together. Never advance the board on an illegal, malformed, stale, or duplicate response. Allow at most one retry per turn and charge it against the displayed cap; pause with a plain explanation if validation still fails.
- Start with a short default cap of six full moves (12 turns, up to 24 requests with one retry each); the viewer may set 1–50 full moves per match. Provider errors pause play. Stop or pause prevents further dispatch; a late response may not silently advance the board after either action. Count every dispatched attempt, including failures, and do not exceed the preflight cap.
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
- **Model selectors:** full OpenRouter catalog, fetched once when the user first clicks into a model field (no separate Load button). Each field is a keyboard-accessible autocomplete over the qualifying models: type words to filter, arrows to move, Enter to pick; each suggestion shows its price per million tokens. Startup stays at zero provider requests. The catalog fetch is not counted against the move-request cap.
- **Cost guard:** any model may be picked. Preflight shows a worst-case cost: catalog prices × a fixed per-request token ceiling (start ~300 output tokens; show the ceiling on screen).
- **Launch:** `./run` syncs deps if needed, starts the server, opens the browser.
- **Prompting:** every turn's prompt lists the legal moves. The single retry also states what failed.
- **Banter tone:** selector before Start, default Playful.
- **Move cap:** default 6 full moves (12 turns, ≤24 requests), adjustable per match in Match setup from 1 to 50 (remembered in the browser). Max requests = 4 × full moves; preflight cost and speech-request counts follow it. *(Changed 2026-12-11; was fixed at 6.)*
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

1. **Board never decides anything** (6 full moves ≈ opening only). → Start every match from **one fixed, sharp, balanced mid-game FEN** where both sides have real tactics within 6 moves. Overrides "normal opening position". Cap stays fixed at 6. *(Superseded later the same day: the move limit is adjustable and the standard opening is selectable; mid-game stays the default.)*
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

## Layout pass (2026-12-11, after live smoke test)

- **Direction:** a comical way to learn chess. The trash talk is center stage; the board is second.
- **Layout:** left: board (fixed 8×8 grid, equal squares, rank/file labels) with one row of controls under it showing only the buttons that apply. Right: **Match setup** as a closed accordion whose summary line shows models, move limit, max requests, and cost; then the trash-talk feed as chat bubbles, newest on top so the action never needs scrolling (White left, Black right, latest line largest; Copy transcript stays chronological); then result and vote.
- **Learning captions:** each accepted move carries an engine-written "What happened" caption (piece, from → to, capture and its point value, check/checkmate). Never model-written.
- **Truthful banter:** the prompt now includes an engine-written list of every piece on the board (by square, with "no queen"/"no rooks" when gone) and the material count, and asks for a joke that helps a beginner see what a move did, with true chess claims.

## Spectator mode (2026-12-11)

- **Toggle** in the controls row (remembered in the browser). When on, each accepted line is read aloud, and the match waits for the line to finish before requesting the next move, so the sides never talk over each other. Pause and Stop cut the current line.
- **Live voices:** `heygen/heygen-voice-1-turbo:free` via OpenRouter `/audio/speech` (free, PCM only; the server wraps it as WAV). White and Black voices are chosen in Match setup (defaults Vincent and Nadine). The server only voices lines already in the match transcript and caches each one, so a match makes at most 12 speech requests. Preflight shows this.
- **Sample replay** stays provider-free: it uses the browser's built-in voice (pitched apart per side). A failed HeyGen request falls back to the browser voice for that line and says so.

## Auto-resume (2026-12-11)

- **Toggle** in the controls row (remembered in the browser). When on, a pause caused by a failure (two invalid replies, or a provider error) resumes by itself: after about 1 s for invalid replies, 5 s for provider errors. The transcript logs "Auto-resumed after …".
- It never undoes the viewer's own Pause (the server records why each pause happened and refuses an automatic resume of a viewer pause).
- Each resume still charges the request cap, so at worst the match ends with **Request cap reached**.

## Start position choice (2026-12-11)

- Match setup has a **Start position** picker: *Sharp mid-game (Fried Liver)* (default, remembered in the browser) or *Standard opening*. This relaxes pre-mortem guard #1, which fixed the mid-game start when the move limit was locked at 6; with an adjustable limit, a full game from move 1 is a reasonable choice.
- The board preview, preflight, setup summary, and the match's first transcript line show the chosen start. Sample replay still starts from the mid-game position.

## Shareable outputs, broadcaster, and continuation (2026-12-12, recorded 2026-12-18)

Built after the sections above; details and checks are in [roadmap.md](roadmap.md). Where this section differs from earlier wording, this section wins.

- **Exports and rematch are in.** Export clip, Export share card, and Rematch with colors swapped were built here, so "Leave in the original" no longer covers color-swapped comparisons or exports, and Copy transcript is not the only export. Matches are still not saved; exports are downloads.
- **Ceilings:** a line is truncated at 480 characters (was ~280); each request has a hard 1000 output tokens and the cost estimate assumes 6000 input tokens (was ~300 output).
- **Prompt context:** full move history, the last 6 lines of dialogue, a pieces list, material, and an engine strategy brief (was "recent moves").
- **Tones:** a 42-tone library chosen per side, with editable character instructions (was one selector, default Playful).
- **Fact-check stamps:** every accepted line is stamped TRUE, CAUGHT LYING, or UNCHECKED by the engine. A wrong CAUGHT is worse than a miss, so threats, plans, "check" used as a verb, and claims about the speaker's own pieces stay UNCHECKED.
- **Commentator:** optional broadcaster model (8 personalities, 4 frequency modes, editable prompt), at most one call per accepted move on its own budget, shown in preflight. Engine templates are the default and the fallback; they state facts and order of play only.
- **Speech:** with commentary voiced, a match makes at most 4 speech requests per full move (was 12 per match).
- **Continuation:** a match that ends at the move limit can be continued for 1–25 more full moves; the request cap grows by 4 per extra full move, and the Continue row shows the added requests and worst-case cost first.
- **Pause:** a viewer Pause always wins over a failure pause, including during an auto-resume wait.

## Fix pass (2026-12-21)

- **Start with prefilled models:** Start loads the model list when nobody has clicked a model field. Free models start at once; paid models show the worst-case cost first and need a second press.
- **CAUGHT needs a plain statement:** only complete, direct claims about the board can be CAUGHT. Answers to the opponent, earlier captures, questions, plans, and idioms stay UNCHECKED, so some false claims are missed on purpose.
- **Unexpected failures:** any unexpected error from a player model pauses like a provider error; from the commentator it falls back to the engine line. A turn never stays in flight.
- **Exports:** the full line always appears; the text shrinks to fit.
- **Screen readers:** a hidden live log announces each new entry once. The visible transcript is no longer the live region.

## Fight Night (2026-12-22)

Chosen by the owner over "Lie Detector" and "Last Words". Replaces **Export clip**; the share card became the fight poster.

- **What it is:** after any match, **Watch Fight Night** plays it as a vertical 1080×1920 video under a minute and records it while it plays. Cold open on the biggest blow, fight poster, the best moves in full with captions timed to each voice, then the result and "You're the judge" (the banter vote moves to the comments).
- **Honest by design:** health is material left on the board, nothing else. A match that ends at the move limit is **No knockout**, never a win on material. Sample replays are marked as scripted on screen and in the title. A lie is called only when the engine stamped it CAUGHT.
- **What makes the cut:** mates, then caught lies and big captures, then checks; quiet moves fill what time is left and the rest are fast-forwarded, so the board never jumps.
- **Look and sound:** letterpress fight poster for the card and ending, dark ring for the action. All effects, drums and crowd are synthesized in the page, so there is nothing to license.
- **Voices:** live matches only, through the existing once-per-line speech route, and only for lines that make the cut. A missing voice plays as captions. The sample has sound effects and no voices.
- **Recording:** real time, MP4 where the browser supports it, otherwise WebM. The page counts its own frames and says so when a take is choppy.

## Short punches (2026-12-22)

Owner's call after the first live Fight Night: the jokes stop carrying the lesson. This replaces "ask for a joke that helps a beginner see what a move did" and the funny-plus-educational prompt.

- **One punch per line, 12 words at most**, said to the opponent as "you", in character, funny to someone who has never played. No square names, notation, or jargon. The engine's "What happened" caption does all the teaching.
- **Answering the opponent is optional**; a line does it only when it can top theirs.
- **No repeats:** a line already used in the match gets the turn's one normal retry. A second repeat is accepted, and the retry is skipped when a later move would need that request, so a joke can never stall or shorten a match.
- The strategy brief stays in the prompt for choosing the move and keeping claims true.
