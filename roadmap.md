# Roadmap

Status as of 2026-12-12. Spec and decisions: [spec.md](spec.md).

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

Confirmed user checks (2026-12-12, reported by the owner):

- Automated suite (`uv run pytest -q`): first 31 passed, then 34 passed after the tone library and strategy brief expansion, each time with 1 unrelated StarletteDeprecationWarning from the FastAPI testclient dependency. The later per-side tone test also passed targeted (`tests/test_chess_clean.py::test_each_side_gets_its_own_tone`, 1 passed), making 35 collected tests in the file.
- Sample replay after a backend restart: stamps render on bubbles (TRUE on the Qf3+ check line, UNCHECKED where no explicit claim is made), and the moment picker correctly settles on Black Nxa1 after an earlier screenshot exposed a zero-score tie bug that crowned a quiet king move. The picker now ignores zero-score moves.
- Export share card: PNG inspected visually. Final board, official result, moment quote with TRUE stamp, and the comments vote pill all fit with no overlap.
- Export clip: user confirmed working for the silent sample and for the live path.
- Bounded live check (1 full move, Haiku vs DeepSeek, Spectator mode on, Auto-resume off): user reported all good for character names, short punchlines, stamps, audible recorded voices in the exported clip, and rematch with colors swapped.

## Open

- **Truthful banter.** With material and a pieces list in the prompt, weaker models still make false claims (4 of 12 lines in one Haiku/DeepSeek run). Shipped: a cheap engine fact-check (`match.fact_check`) stamps each accepted line TRUE, CAUGHT LYING, or UNCHECKED beside its caption, and the prompt now asks for one short punchline (the caption does the teaching). Also shipped: an 18-tone banter library in Match setup with a separate tone selected for each side, and an engine-written strategy brief (`match.strategy_brief`: king pressure, hanging pieces, this-turn captures and checks, opponent last-move threats, pawn cracks) so lines can be hilarious, interesting, and chess educational by aiming at a concrete idea. Open: watch CAUGHT rate and wit quality on live runs with the new tones and brief. Widen the checker (forks, squares) only if caught claims keep slipping through.
- **HeyGen voice list is hard-coded** (`openrouter.TTS_VOICES`). Refresh it if the provider changes it.
- **One live match at a time, nothing saved.** Deliberate for v1; persistence stays in the original app.
