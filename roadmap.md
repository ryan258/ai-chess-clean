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

## Open

- **Truthful banter.** With material and a pieces list in the prompt, weaker models still make false claims (4 of 12 lines in one Haiku/DeepSeek run). Shipped: a cheap engine fact-check (`match.fact_check`) stamps each accepted line TRUE, CAUGHT LYING, or UNCHECKED beside its caption, and the prompt now asks for one short punchline (the caption does the teaching). Open: watch the CAUGHT rate on live runs, and widen the checker (forks, squares) only if caught claims keep slipping through.
- **HeyGen voice list is hard-coded** (`openrouter.TTS_VOICES`). Refresh it if the provider changes it.
- **One live match at a time, nothing saved.** Deliberate for v1; persistence stays in the original app.
