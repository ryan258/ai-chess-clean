"""FastAPI server. Starting it makes zero provider requests; the browser drives one turn per call."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

import chess

import match as m
import openrouter

ROOT = Path(__file__).parent


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=value lines; real environment variables win. Never writes the file."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))


load_env()
TOKEN = secrets.token_urlsafe(16)  # per launch; another website can't read it, so it can't spend requests

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# Blocks DNS-rebinding pages from reaching the API under a foreign hostname.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.state.catalog = None  # dict id -> model, filled on the first click into a model field
app.state.provider = None  # tests inject a scripted provider here
app.state.speaker = None  # tests inject a fake text-to-speech here
app.state.matches = {}


def guard(request: Request, x_token: str | None = Header(None)) -> None:
    if x_token != TOKEN:
        raise HTTPException(403, "missing or wrong page token; reload the page")
    origin = request.headers.get("origin")
    if origin and origin.split("://", 1)[-1].split(":")[0] not in ("127.0.0.1", "localhost"):
        raise HTTPException(403, "foreign origin")


def live_ready() -> bool:
    return app.state.provider is not None or openrouter.key() is not None


def provider():
    return app.state.provider or openrouter.make_provider(app.state.catalog or {})


def get_match(match_id: str) -> m.Match:
    found = app.state.matches.get(match_id)
    if not found:
        raise HTTPException(404, "no such match (matches are not saved across restarts)")
    return found


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    config = {
        "token": TOKEN, "live": live_ready(), "start_fen": m.START_FEN,
        "positions": {k: {"label": label, "fen": fen} for k, (label, fen) in m.POSITIONS.items()}, "full_moves": m.FULL_MOVES, "max_full_moves": m.MAX_FULL_MOVES,
        "input_tokens": m.INPUT_TOKENS, "output_tokens": m.OUTPUT_TOKENS,
        "tones": {k: v for k, v in m.TONES.items()}, "voices": openrouter.TTS_VOICES,
    }
    html = (ROOT / "static" / "index.html").read_text()
    return html.replace("/*CONFIG*/null", json.dumps(config).replace("</", "<\\/"))


@app.get("/api/models", dependencies=[Depends(guard)])
def models() -> list[dict]:
    if app.state.catalog is None:
        try:
            app.state.catalog = {x["id"]: x for x in openrouter.fetch_catalog()}
        except m.ProviderError as e:
            raise HTTPException(502, f"Could not load the model list: {e}")
    return list(app.state.catalog.values())


@app.get("/api/sample")
def sample() -> list[dict]:
    return m.sample_replay()


@app.post("/api/match", dependencies=[Depends(guard)])
def create(white: str = Body(...), black: str = Body(...), tone: str = Body("playful"),
           tone_white: str | None = Body(None), tone_black: str | None = Body(None),
           voice_white: str = Body("vincent"), voice_black: str = Body("nadine"),
           full_moves: int = Body(m.FULL_MOVES), start: str = Body("midgame")) -> dict:
    if not live_ready():
        raise HTTPException(400, "No OpenRouter key in .env, so live play is unavailable. Try Sample replay.")
    catalog = app.state.catalog or {}
    for side, model_id in (("White", white), ("Black", black)):
        if model_id not in catalog:
            raise HTTPException(400, f"{side} model {model_id!r} is not in the loaded model list.")
    if tone not in m.TONES or (tone_white or tone) not in m.TONES or (tone_black or tone) not in m.TONES:
        raise HTTPException(400, "unknown tone")
    if not 1 <= full_moves <= m.MAX_FULL_MOVES:
        raise HTTPException(400, f"move limit must be 1 to {m.MAX_FULL_MOVES} full moves")
    if start not in m.POSITIONS:
        raise HTTPException(400, "unknown start position")
    if voice_white not in openrouter.TTS_VOICES or voice_black not in openrouter.TTS_VOICES:
        raise HTTPException(400, "unknown voice")
    new = m.Match(white=white, black=black, tone=tone, white_tone=tone_white or tone, black_tone=tone_black or tone,
                  voices={"White": voice_white, "Black": voice_black},
                  full_moves=full_moves, start=start, board=chess.Board(m.POSITIONS[start][1]))
    new.log(f"Live match: {white} (White) vs {black} (Black). Start: {m.POSITIONS[start][0]}. {full_moves} full moves, up to {new.max_requests} requests.")
    app.state.matches = {new.id: new}  # ponytail: one live match at a time; no persistence in v1
    return new.view()


@app.get("/api/match/{match_id}", dependencies=[Depends(guard)])
def state(match_id: str) -> dict:
    return get_match(match_id).view()


@app.post("/api/match/{match_id}/turn", dependencies=[Depends(guard)])
def turn(match_id: str, ply: int = Body(..., embed=True)) -> dict:
    game = get_match(match_id)
    try:
        game.play_turn(ply, provider())
    except m.Conflict as e:
        raise HTTPException(409, str(e))
    return game.view()


@app.post("/api/match/{match_id}/speak/{index}", dependencies=[Depends(guard)])
def speak(match_id: str, index: int) -> Response:
    """Voice one accepted line. Only transcript lines can be spoken, and each at most once (cached)."""
    game = get_match(match_id)
    with game.lock:
        entry = game.transcript[index] if 0 <= index < len(game.transcript) else None
        cached = game.audio.get(index)
    if not entry or entry["kind"] != "line":
        raise HTTPException(404, "no spoken line at that index")
    if cached is None:
        try:
            cached = (app.state.speaker or openrouter.speak)(entry["text"], game.voices[entry["color"]])
        except m.ProviderError as e:
            raise HTTPException(502, f"Voice unavailable: {e}")
        with game.lock:
            cached = game.audio.setdefault(index, cached)
    return Response(cached, media_type="audio/wav")


@app.post("/api/match/{match_id}/{action}", dependencies=[Depends(guard)])
def control(match_id: str, action: str, auto: bool = Body(False, embed=True)) -> dict:
    game = get_match(match_id)
    if action not in ("pause", "resume", "stop"):
        raise HTTPException(404, "unknown action")
    game.resume(auto) if action == "resume" else getattr(game, action)()
    return game.view()


@app.put("/api/match/{match_id}/vote", dependencies=[Depends(guard)])
def vote(match_id: str, choice: str = Body(..., embed=True)) -> dict:
    game = get_match(match_id)
    if game.status != "over":
        raise HTTPException(409, "vote opens when the match ends")
    if choice not in ("white", "black", "tie", "unjudged"):
        raise HTTPException(400, "choice must be white, black, tie, or unjudged")
    game.vote = choice  # never touches game.result
    return game.view()
