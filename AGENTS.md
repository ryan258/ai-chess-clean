# AGENTS.md

Production-quality personal tool: local, single-user, one command to start (`./run`, port 8010). Spec and decisions: `spec.md`. Status and open items: `roadmap.md`.

- Files: `match.py` (rules, captions, prompt, turn loop, start positions, sample replay), `openrouter.py` (catalog filter, chat calls, HeyGen speech as PCM→WAV; stdlib only), `app.py` (FastAPI routes, token + Origin + host guard), `static/index.html` (whole UI), `tests/` (offline; a fixture blocks the network).
- python-chess owns the position, legality and result. Model text is untrusted: render it with `textContent` only.
- Each match's cap is `Match.max_requests` (4 per full move; 1–50 full moves). Every dispatched attempt counts, retries included; never dispatch past it. Auto-resume only undoes `invalid`/`provider` pauses, never a viewer Pause.
- Player lines are one joke, 12 words at most; the engine caption teaches. A repeated line gets the turn's one retry only when requests are spare (`Match._used_up`), and never blocks a legal move.
- Commentator: optional broadcaster model, at most one call per accepted move (`Match.max_commentary`), counted apart from the player cap; any failure falls back to engine templates. `POST /api/match/{id}/extend` continues a move-limit finish for 1–25 full moves and grows both budgets.
- Fact-check stamps (`match.fact_check`): a wrong CAUGHT is worse than a miss. Only the plain statements in the `_SAYS_` patterns can be CAUGHT. Engine commentary templates state facts and order of play only.
- Speech: `POST /api/match/{id}/speak/{index}` and `/commentary-speak/{index}` voice accepted transcript lines and their commentary only, at most once each (cached per match).
- Tests and startup make zero provider requests. Live (paid) matches only when Ryan asks.
- Fight Night (`fightScript`, `drawFight`, `scoreFight`, `playFight` in the page): `drawFight` is a pure function of time. Health is material only, a move-limit finish is never shown as a win, and scripted samples stay labeled.
- The key lives only in the gitignored `.env`. Never log it, send it to the browser, or commit it.
- No persistence, tournaments, rankings, archives, or engine analysis in v1 (see spec "Leave in the original").
- Never `git add`/`commit`/`push` or deploy without Ryan explicitly naming that action.
- Original app `~/Projects/ai-chess` is a behavioral reference only; don't modify it.

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **ai-chess-clean** (185 symbols, 440 relationships, 17 execution flows).

> Index stale? Run `node .gitnexus/run.cjs analyze --index-only` from the project root — it auto-selects an available runner. No `.gitnexus/run.cjs` yet? Bootstrap with `npx`, `bunx`, or `pnpm dlx` — e.g. `bunx gitnexus@latest analyze` (npm 11 npx crash; #1939).

## Always Do

- **MUST run impact before editing.** Use `impact({target: "symbolName", direction: "upstream"})` or `node .gitnexus/run.cjs impact "symbolName" --direction upstream --repo .`; report callers, processes, and risk. Never substitute grep for graph analysis.
- **MUST analyze graph changes before committing.** Use `detect_changes({scope: "all"})` (MCP) or `node .gitnexus/run.cjs detect-changes --scope all --repo .` (CLI fallback). `partial: true` or `truncated: true` is not a clean check — a zero means unseen, not unaffected; re-run it. For regression review: `detect_changes({scope: "compare", base_ref: "main"})` or `node .gitnexus/run.cjs detect-changes --scope compare --base-ref "main" --repo .`.
- MUST warn on HIGH/CRITICAL `risk` pre-edit; never use `riskSharedAxes` to waive a HIGH/CRITICAL `risk` warning. Compare File/symbol: MCP File omits axes; Graph-RAG expands File.
- **MUST treat `risk: UNKNOWN` as unresolved, not as low.** An empty caller set is not evidence the symbol is unused — it can also mean the callers are not resolvable by the index (plain-object property access, dynamic dispatch, cross-language calls). `impact` pairs `UNKNOWN` with a `riskNote` saying so. Confirm with a text search before treating the symbol as safe to change or delete; do not proceed on the strength of a zero.
- **MUST use `query({search_query: "concept"})` for concepts/flows, `context({name: "symbolName"})` for a named symbol, or `impact` for blast radius, on read-only callers, dependencies, imports, or execution flow.** Graph first; text search only for empty/`UNKNOWN`/literals.
- For security review, `explain({target: "fileOrSymbol"})` lists taint findings (source→sink flows; needs `analyze --pdg`).

## Never Do

- NEVER edit a function, class, or method before MCP/CLI impact analysis.
- NEVER ignore HIGH or CRITICAL risk warnings from impact analysis, and never read `UNKNOWN` as an all-clear — it means the walk could not answer, which is the one verdict that requires confirming by other means.
- NEVER rename symbols with find-and-replace — use `rename` which understands the call graph.
- NEVER commit before MCP/CLI graph change analysis.

## Resources

| Resource | Use for |
| --- | --- |
| `gitnexus://repo/ai-chess-clean/context` | Codebase overview, check index freshness |
| `gitnexus://repo/ai-chess-clean/clusters` | All functional areas |
| `gitnexus://repo/ai-chess-clean/processes` | All execution flows |
| `gitnexus://repo/ai-chess-clean/process/{name}` | Step-by-step execution trace |

## CLI

| Task | Read this skill file |
| --- | --- |
| Understand architecture / "How does X work?" | `.claude/skills/gitnexus-exploring/SKILL.md` |
| Blast radius / "What breaks if I change X?" | `.claude/skills/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs / "Why is X failing?" | `.claude/skills/gitnexus-debugging/SKILL.md` |
| Rename / extract / split / refactor | `.claude/skills/gitnexus-refactoring/SKILL.md` |
| Tools, resources, schema reference | `.claude/skills/gitnexus-guide/SKILL.md` |
| Index, status, clean, wiki CLI commands | `.claude/skills/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->
