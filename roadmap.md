# Roadmap

Status as of 2026-12-22. Spec and decisions: [spec.md](spec.md).

## v1: done

| Acceptance check (spec) | Status |
| --- | --- |
| Scripted: alternating legal moves, paired banter, separate vote | Done (offline tests) |
| Illegal/malformed replies, provider failure, cap, late reply after Pause/Stop | Done (offline tests and scripted browser runs) |
| Sample replay and tests stay offline | Done (`no_network` fixture) |
| Bounded live smoke test | Done: Haiku vs DeepSeek (12 requests, 0 rejections); Nemotron 3.5 Super VL free (many illegal moves, about half the claims false) |
| Side-by-side with the original | Done: 7 first-time setup steps vs 10; cold start 0.22–0.28 s vs 0.35 s |

Added after the spec: trash-talk-first layout with beginner captions, newest line on top, model autocomplete, pieces list in the prompt, Spectator mode (HeyGen voices, paced), Auto-resume, adjustable move limit (1–50), standard or mid-game start.

Shareable outputs (2026-12-12): character names for model IDs, fact-check stamps, moment of the match, vertical clip export with voices and burned-in captions, PNG share card with a comments vote prompt, copy text upgraded with stamps and moment, and rematch with colors swapped. Matches still are not saved server-side; exports are on-demand downloads.

Broadcast commentary, custom personas, and match continuation (2026-12-12): optional AI Commentator model with 8 broadcaster personalities (`COMMENTARY_TONES`), editable broadcaster prompt, 4 frequency modes (`every`, `big`, `quiet`, `off`), and broadcaster TTS endpoint (`/api/match/{id}/commentary-speak/{index}`), with deterministic engine-fact templates as the default/fallback; expanded 42-tone character library (`TONES`) plus per-side editable character instructions; full chronological move history and recent 6-line dialogue callbacks in prompts; `.env` default model prefill (`DEFAULT_WHITE_MODEL`, `DEFAULT_BLACK_MODEL`, `DEFAULT_COMMENTATOR_MODEL`); match continuation past move limit (`POST /api/match/{id}/extend`, 1–25 extra full moves); move history board scrubber and captured-material advantage display (`+N`).

Confirmed user checks (2026-12-12, reported by the owner):

- Automated suite (`uv run pytest -q`): 47 passed (including 12 new tests covering `.env` defaults, broadcaster TTS caching, full history & dialogue callbacks, AI commentator budget/fallback/personalities/modes, custom instructions, and match continuation), with 1 unrelated StarletteDeprecationWarning from the FastAPI testclient dependency.
- Sample replay after a backend restart: stamps render on bubbles (TRUE on the Qf3+ check line, UNCHECKED where no explicit claim is made), and the moment picker correctly settles on Black Nxa1 after an earlier screenshot exposed a zero-score tie bug that crowned a quiet king move. The picker now ignores zero-score moves.
- Export share card: PNG inspected visually. Final board, official result, moment quote with TRUE stamp, and the comments vote pill all fit with no overlap.
- Export clip: user confirmed working for the silent sample and for the live path.
- Bounded live check (1 full move, Haiku vs DeepSeek, Spectator mode on, Auto-resume off): user reported all good for character names, short punchlines, stamps, audible recorded voices in the exported clip, and rematch with colors swapped.

Review pass (2026-12-18, not yet live-checked): a viewer Pause now wins a race with a provider error and works during an auto-resume wait; the fact-check leaves threats, plans, "check" used as a verb, and own-piece claims UNCHECKED, and accepts "down a knight" when one was lost earlier; engine commentary states facts and order of play only (no "cashes in the idea from"); the clip hook frame names the real start; Continue shows the extra requests and worst-case cost. Automated suite: 49 passed.

Fix pass (2026-12-21, checked offline in the browser, not yet live-checked): Start works with models prefilled from `.env`; fair lines are no longer stamped CAUGHT LYING; the captured panel shows the real pieces and score; exports keep the whole line; a connection cut mid-reply pauses instead of jamming the match; screen readers hear each new line once. Automated suite: 92 passed, including two that run the page's own script in Node (skipped if Node is missing).

Fight Night (2026-12-22): Export clip replaced by a recorded fight video, share card replaced by a fight poster. A scripted match with stand-in voices recorded at 1080×1920, a steady 30 fps and −15.7 LUFS, with a caught lie and a checkmate. Automated suite: 100 passed.

First paid Fight Night (2026-12-22, Claude Sonnet 5 as Gladiator vs GPT-6 Sol as Dry butler, owner approved up to $0.53): 12 legal moves in 12 requests, lines of 7–11 words that answer each other, both queens traded. Recorded at 57 s, steady 30 fps, −13.4 LUFS, HeyGen voices, all 12 lines on screen. For comparison, free Nemotron with the same prompt was usable but hit and miss. Same day: dead air trimmed from voice clips so setups are not cut from their punchlines, and model names print as "Claude Sonnet 5" and "GPT-6 Sol".

## Open

- **A lie caught on camera.** No live Fight Night has had one yet, so the low blow has only been seen in rehearsal.
- **Truthful banter.** With material and a pieces list in the prompt, weaker models still make false claims (4 of 12 lines in one Haiku/DeepSeek run). Shipped: a cheap engine fact-check (`match.fact_check`) stamps each accepted line TRUE, CAUGHT LYING, or UNCHECKED beside its caption, and the prompt now asks for one short punchline (the caption does the teaching). Also shipped: a 42-tone banter library in Match setup with a separate tone selected for each side, and an engine-written strategy brief (`match.strategy_brief`: king pressure, hanging pieces, this-turn captures and checks, opponent last-move threats, pawn cracks) so lines can be hilarious, interesting, and chess educational by aiming at a concrete idea. Open: watch CAUGHT rate and wit quality on live runs with the new tones and brief. Widen the checker (forks, squares) only if caught claims keep slipping through.
- **HeyGen voice list is hard-coded** (`openrouter.TTS_VOICES`). Refresh it if the provider changes it.
- **One live match at a time, nothing saved.** Deliberate for v1; persistence stays in the original app.
