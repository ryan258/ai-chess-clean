"""Offline acceptance tests. A scripted provider stands in for OpenRouter; any real network call fails the run."""
import http.client
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

import chess
import pytest
from fastapi.testclient import TestClient

import app as server
import match as m
import openrouter


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        pytest.fail("a test tried to reach the network")  # not an Exception, so the turn loop can't swallow it
    monkeypatch.setattr(urllib.request, "urlopen", boom)


class Script:
    """Scripted provider: returns replies in order and records (model, messages)."""
    def __init__(self, replies, during=None):
        self.replies, self.calls, self.during = list(replies), [], during

    def __call__(self, model, messages):
        self.calls.append((model, messages))
        if self.during:
            self.during(len(self.calls))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def reply(move, line="Take that."):
    return json.dumps({"move": move, "line": line})


GOOD = [reply(san, f"line {i}") for i, (san, _) in enumerate(m.SAMPLE)]


@pytest.fixture
def client():
    server.app.state.catalog = {i: {"id": i, "name": i, "prompt": 1e-6, "completion": 2e-6, "reasoning": False}
                                for i in ("a/white", "b/black")}
    server.app.state.matches = {}
    c = TestClient(server.app, base_url="http://127.0.0.1")
    c.headers["X-Token"] = server.TOKEN
    yield c
    server.app.state.provider = None
    server.app.state.commentator_provider = None
    server.app.state.catalog = None


def start(client, script):
    server.app.state.provider = script
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "tone": "playful"})
    assert r.status_code == 200, r.text
    return r.json()


def play(client, g):
    return client.post(f"/api/match/{g['id']}/turn", json={"ply": g["ply"]})


def test_scripted_match_alternates_pairs_banter_and_keeps_vote_separate(client):
    script = Script(GOOD)
    g = start(client, script)
    while g["status"] == "running":
        g = play(client, g).json()
    assert g["result"] == "Move limit reached"
    assert [c[0] for c in script.calls] == ["a/white", "b/black"] * 6
    assert g["sans"] == [s for s, _ in m.SAMPLE] and g["requests_used"] == 12
    lines = [e for e in g["transcript"] if e["kind"] == "line"]
    assert [(e["san"], e["text"], e["color"]) for e in lines] == [
        (s, f"line {i}", "White" if i % 2 == 0 else "Black") for i, (s, _) in enumerate(m.SAMPLE)]
    v = client.put(f"/api/match/{g['id']}/vote", json={"choice": "black"}).json()
    assert v["vote"] == "black" and v["result"] == "Move limit reached"


def test_illegal_then_legal_uses_one_retry(client):
    script = Script([reply("Qxh8"), reply("Nxf7")])
    g = play(client, start(client, script)).json()
    assert g["sans"] == ["Nxf7"] and g["requests_used"] == 2
    assert "not legal" in json.dumps(g["transcript"])
    assert "rejected" in script.calls[1][1][1]["content"]  # retry says what failed


def test_repeated_joke_gets_one_retry_and_never_blocks_the_move(client):
    script = Script([reply("Nxf7", "Free horse!"), reply("Kxf7", "free horse"), reply("Kxf7", "I ate it."),
                     reply("Qf3+", "Free horse!"), reply("Qf3+", "Free horse!")])
    g = start(client, script)
    for _ in range(3):
        g = play(client, g).json()
    lines = [e["text"] for e in g["transcript"] if e["kind"] == "line"]
    assert lines == ["Free horse!", "I ate it.", "Free horse!"]  # a second repeat is accepted rather than stalling play
    assert g["status"] == "running" and g["requests_used"] == 5
    assert "already used" in script.calls[2][1][1]["content"]


def test_repeated_joke_never_spends_a_request_a_later_move_needs(client):
    script = Script([reply("Nxf7", "Same."), reply("Kxf7", "Same.")])
    g = play(client, start(client, script)).json()
    game = server.app.state.matches[g["id"]]
    game.requests_used = game.max_requests - 11  # exactly one request left per remaining move
    g = play(client, g).json()
    assert g["sans"] == ["Nxf7", "Kxf7"] and len(script.calls) == 2


def test_malformed_twice_pauses_board_unchanged_and_resume_gets_fresh_budget(client):
    script = Script(["not json", '{"move": "Nxf7"}', reply("e7e5"), reply("Nxf7")])
    g = play(client, start(client, script)).json()
    assert g["status"] == "paused" and g["fen"] == m.START_FEN and g["requests_used"] == 2
    assert play(client, g).status_code == 409  # paused: nothing dispatched
    g = client.post(f"/api/match/{g['id']}/resume").json()
    g = play(client, g).json()  # "e7e5" is not legal for White; the retry lands
    assert g["sans"] == ["Nxf7"] and g["requests_used"] == 4 and len(script.calls) == 4


def test_provider_error_pauses_without_retry(client):
    script = Script([m.ProviderError("HTTP 503: busy")])
    g = play(client, start(client, script)).json()
    assert g["status"] == "paused" and g["requests_used"] == 1 and g["fen"] == m.START_FEN
    assert "HTTP 503" in g["transcript"][-1]["text"]


def test_cap_is_never_exceeded():
    game = m.Match("a", "b")
    script = Script(["junk"] * 40)
    for _ in range(30):
        if game.status == "paused":
            game.resume()
        if game.status == "over":
            break
        game.play_turn(game.ply, script)
    assert game.result == "Request cap reached"
    assert game.requests_used == m.MAX_REQUESTS == len(script.calls)
    assert game.board.fen() == m.START_FEN


def test_late_reply_after_stop_is_discarded():
    game = m.Match("a", "b")
    script = Script([reply("Nxf7")], during=lambda n: game.stop())
    game.play_turn(0, script)
    assert game.ply == 0 and game.result == "Stopped by viewer"
    assert "discarded" in game.transcript[-1]["text"] and len(script.calls) == 1


def test_pause_mid_flight_lets_reply_land_then_pauses():
    game = m.Match("a", "b")
    game.play_turn(0, Script([reply("Nxf7")], during=lambda n: game.pause()))
    assert game.sans == ["Nxf7"] and game.status == "paused"


def test_pause_mid_flight_blocks_retry():
    game = m.Match("a", "b")
    script = Script(["junk", reply("Nxf7")], during=lambda n: game.pause())
    game.play_turn(0, script)
    assert game.status == "paused" and game.ply == 0 and len(script.calls) == 1


def test_stale_and_duplicate_turns_dispatch_nothing():
    game = m.Match("a", "b")
    with pytest.raises(m.Conflict):
        game.play_turn(5, Script([]))
    game.inflight = True
    with pytest.raises(m.Conflict):
        game.play_turn(0, Script([]))
    assert game.requests_used == 0


def test_checkmate_ends_with_chess_result():
    game = m.Match("a", "b")
    game.board = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
    game.play_turn(0, Script([reply("Ra8#")]))
    assert game.result == "Checkmate: White wins" and game.status == "over"


def test_parse_reply_accepts_uci_and_truncates_long_lines():
    board = chess.Board(m.START_FEN)
    move, line = m.parse_reply(board, json.dumps({"move": "g5f7", "line": "x" * 500}))
    assert board.san(move) == "Nxf7" and len(line) == m.LINE_CHARS
    with pytest.raises(ValueError):
        m.parse_reply(board, reply("Nxf7", "   "))


def test_prompt_fits_input_ceiling_and_lists_legal_moves():
    board = chess.Board(m.START_FEN)
    msgs = m.build_messages(board, [], "x" * m.LINE_CHARS, "sharp", "someone/model-with-a-long-name", "y" * 200)
    text = "".join(x["content"] for x in msgs)
    assert "Nxf7" in text and "Legal moves" in text
    assert len(text) / 3 < m.INPUT_TOKENS  # conservative chars-per-token


def test_sample_replay_is_legal_and_offline(client):
    steps = client.get("/api/sample").json()
    assert len(steps) == m.MAX_TURNS and steps[0]["san"] == "Nxf7"


def test_env_default_models_reach_page_config(client, monkeypatch):
    monkeypatch.setenv("DEFAULT_WHITE_MODEL", "a/white")
    monkeypatch.setenv("DEFAULT_BLACK_MODEL", "b/black")
    monkeypatch.setenv("DEFAULT_COMMENTATOR_MODEL", "a/white")
    text = client.get("/").text
    assert '"default_models": {"white": "a/white", "black": "b/black", "commentator": "a/white"}' in text
    for key in ("DEFAULT_WHITE_MODEL", "DEFAULT_BLACK_MODEL", "DEFAULT_COMMENTATOR_MODEL"):
        monkeypatch.delenv(key, raising=False)
    assert '"default_models": {"white": "", "black": "", "commentator": ""}' in client.get("/").text


def test_startup_page_is_offline_and_guarded(client):
    assert '"token"' in client.get("/").text
    assert client.post("/api/match", json={}, headers={"X-Token": "nope"}).status_code == 403
    assert client.post("/api/match", json={"white": "a/white", "black": "b/black"},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert TestClient(server.app, base_url="http://evil.example").get("/").status_code == 400


def test_unknown_model_and_missing_key_are_refused(client, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black"})
    assert r.status_code == 400 and "Sample replay" in r.json()["detail"]
    server.app.state.provider = Script([])
    r = client.post("/api/match", json={"white": "zzz/unknown", "black": "b/black"})
    assert r.status_code == 400


def test_catalog_filter_and_request_body(monkeypatch):
    base = {"pricing": {"prompt": "0.000001", "completion": "0.000002"},
            "architecture": {"output_modalities": ["text"]}}
    ok = {**base, "id": "x/ok", "supported_parameters": ["structured_outputs", "reasoning"], "reasoning": {"mandatory": False}}
    forced = {**ok, "id": "x/think", "reasoning": {"mandatory": True}}
    plain = {**base, "id": "x/plain", "supported_parameters": ["max_tokens"]}
    router = {**ok, "id": "x/auto", "pricing": {"prompt": "-1", "completion": "-1"}}
    monkeypatch.setattr(openrouter, "_request", lambda path, body=None, timeout=0: {"data": [ok, forced, plain, router]})
    cat = {x["id"]: x for x in openrouter.fetch_catalog()}
    assert list(cat) == ["x/ok"]
    sent = {}
    def fake(path, body=None, timeout=0):
        sent.update(body)
        return {"choices": [{"message": {"content": reply("Nxf7")}}]}
    monkeypatch.setattr(openrouter, "_request", fake)
    assert openrouter.make_provider(cat)("x/ok", [])
    assert sent["max_tokens"] == m.OUTPUT_TOKENS and sent["reasoning"] == {"enabled": False}
    assert sent["response_format"]["json_schema"]["strict"] is True


def test_engine_captions_and_material_teach_truthfully():
    board = chess.Board(m.START_FEN)
    assert m.describe(board, board.parse_san("Nxf7")) == "White's knight moves g5 → f7 and takes a pawn (worth 1)."
    assert "Checkmate!" in m.describe(chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"), chess.Move.from_uci("a1a8"))
    board.push_san("Nxf7")
    assert "Black 37" in m.material(board) and "White is up 1" in m.material(board)
    msgs = m.build_messages(board, ["Nxf7"], None, "playful", "x", None)[1]["content"]
    assert "takes a pawn" in msgs and "Material: White 38, Black 37" in msgs


def test_accepted_line_carries_its_caption(client):
    g = play(client, start(client, Script([reply("Nxf7")]))).json()
    assert g["transcript"][-1]["fact"].startswith("White's knight moves g5 → f7")
    assert all(s["fact"] for s in client.get("/api/sample").json())


def test_pieces_list_names_every_piece_and_missing_queens_and_rooks():
    board = chess.Board(m.START_FEN)
    assert m.pieces(board).startswith("White: king e1, queen d1, rooks a1 h1, bishops c1 c4, knights b1 g5, pawns a2 b2 c2 d2 f2 g2 h2")
    assert m.pieces(chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")).endswith("Black: king g8, no queen, no rooks, pawns f7 g7 h7")
    assert "Pieces on the board: White: king e1, queen d1" in m.build_messages(board, [], None, "playful", "x", None)[1]["content"]


def test_speak_voices_only_transcript_lines_once_each(client):
    spoken = []
    server.app.state.speaker = lambda text, voice: spoken.append((text, voice)) or b"RIFFfake"
    try:
        g = start(client, Script([reply("Nxf7", "Fried liver!")]))
        assert client.post(f"/api/match/{g['id']}/speak/0").status_code == 404  # status line, not dialogue
        g = play(client, g).json()
        i = len(g["transcript"]) - 1
        for _ in range(2):
            r = client.post(f"/api/match/{g['id']}/speak/{i}")
            assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
        assert spoken == [("Fried liver!", "vincent")]  # cached: one provider request per line
        assert client.post(f"/api/match/{g['id']}/speak/99").status_code == 404
        assert client.post(f"/api/match/{g['id']}/speak/{i}", headers={"X-Token": "nope"}).status_code == 403
    finally:
        server.app.state.speaker = None


def test_commentary_speak_voices_broadcaster_once_each(client):
    spoken = []
    server.app.state.speaker = lambda text, voice: spoken.append((text, voice)) or b"RIFFfake"
    server.app.state.provider = Script([reply("Nxf7", "Fried liver!")])
    try:
        bad = client.post("/api/match", json={"white": "a/white", "black": "b/black", "voice_commentator": "nobody"})
        assert bad.status_code == 400
        r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "voice_commentator": "lucian"})
        assert r.status_code == 200, r.text
        g = play(client, r.json()).json()
        i = len(g["transcript"]) - 1
        line = g["transcript"][i]
        assert client.post(f"/api/match/{g['id']}/commentary-speak/0").status_code == 404
        for _ in range(2):
            resp = client.post(f"/api/match/{g['id']}/commentary-speak/{i}")
            assert resp.status_code == 200 and resp.headers["content-type"] == "audio/wav"
        assert spoken == [(line["commentary"], "lucian")]  # cached: one provider request per commentary
        assert client.post(f"/api/match/{g['id']}/commentary-speak/99").status_code == 404
        assert client.post(f"/api/match/{g['id']}/speak/{i}").status_code == 200
        assert spoken[-1] == (line["text"], "vincent") and len(spoken) == 2
    finally:
        server.app.state.speaker = None


def test_speak_failure_is_reported_and_bad_voice_refused(client):
    def down(text, voice):
        raise m.ProviderError("HTTP 503: busy")
    server.app.state.speaker = down
    try:
        g = play(client, start(client, Script([reply("Nxf7")]))).json()
        r = client.post(f"/api/match/{g['id']}/speak/{len(g['transcript']) - 1}")
        assert r.status_code == 502 and "HTTP 503" in r.json()["detail"]
        r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "voice_white": "nobody"})
        assert r.status_code == 400
    finally:
        server.app.state.speaker = None


def test_pcm_is_wrapped_as_playable_wav():
    import io, wave
    w = wave.open(io.BytesIO(openrouter.pcm_to_wav(b"\x01\x00" * 44100, "audio/pcm;rate=44100;channels=1")))
    assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (44100, 1, 2, 44100)


def test_move_limit_is_per_match_and_validated(client):
    server.app.state.provider = Script(GOOD)
    for bad in (0, 51):
        assert client.post("/api/match", json={"white": "a/white", "black": "b/black", "full_moves": bad}).status_code == 400
    g = client.post("/api/match", json={"white": "a/white", "black": "b/black", "full_moves": 1}).json()
    assert g["max_requests"] == 4 and g["full_moves"] == 1
    while g["status"] == "running":
        g = play(client, g).json()
    assert g["result"] == "Move limit reached" and g["ply"] == 2


def test_auto_resume_undoes_failure_pauses_only(client):
    g = play(client, start(client, Script(["junk", "junk", reply("Nxf7")]))).json()
    assert g["status"] == "paused" and g["pause_reason"] == "invalid"
    g = client.post(f"/api/match/{g['id']}/resume", json={"auto": True}).json()
    assert g["status"] == "running" and g["transcript"][-1]["text"] == "Auto-resumed after invalid replies."
    g = client.post(f"/api/match/{g['id']}/pause").json()
    assert g["pause_reason"] == "viewer"
    g = client.post(f"/api/match/{g['id']}/resume", json={"auto": True}).json()
    assert g["status"] == "paused"  # the viewer's own Pause is never auto-undone
    g = client.post(f"/api/match/{g['id']}/resume").json()
    assert g["status"] == "running" and play(client, g).json()["sans"] == ["Nxf7"]


@pytest.mark.parametrize("timing", ["during", "after"])
def test_viewer_pause_wins_provider_error_race(timing):
    game = m.Match("a", "b")
    script = Script([m.ProviderError("offline")],
                    during=(lambda n: game.pause()) if timing == "during" else None)
    game.play_turn(0, script)
    if timing == "after":
        game.pause()
    game.resume(auto=True)
    assert game.status == "paused" and game.pause_reason == "viewer"
    assert game.requests_used == 1 and game.ply == 0 and not game.inflight
    assert any("offline" in entry["text"] for entry in game.transcript)
    game.resume()
    assert game.status == "running" and game.pause_reason is None


def test_provider_error_pause_is_auto_resumable():
    game = m.Match("a", "b")
    game.play_turn(0, Script([m.ProviderError("HTTP 429: rate limited")]))
    assert game.pause_reason == "provider"
    game.resume(auto=True)
    assert game.status == "running" and "provider error" in game.transcript[-1]["text"]


def test_match_can_start_from_the_standard_opening(client):
    script = Script([reply("e4")])
    server.app.state.provider = script
    assert client.post("/api/match", json={"white": "a/white", "black": "b/black", "start": "nowhere"}).status_code == 400
    g = client.post("/api/match", json={"white": "a/white", "black": "b/black", "start": "standard"}).json()
    assert g["fen"] == chess.STARTING_FEN and "Start: Standard opening." in g["transcript"][0]["text"]
    g = play(client, g).json()
    assert g["sans"] == ["e4"] and chess.STARTING_FEN in script.calls[0][1][1]["content"]


def test_provider_error_payload_as_plain_string(monkeypatch):
    monkeypatch.setattr(openrouter, "_request", lambda path, body=None, timeout=0: {"error": "quota exceeded"})
    with pytest.raises(m.ProviderError, match="quota exceeded"):
        openrouter.make_provider({})("x/ok", [])


def test_short_name_turns_model_ids_into_characters():
    names = {"anthropic/claude-haiku-4-5": "Claude Haiku 4.5", "anthropic/claude-sonnet-5": "Claude Sonnet 5",
             "openai/gpt-6-sol": "GPT-6 Sol", "openai/gpt-5": "GPT-5", "openai/gpt-4o-2024-11-20": "GPT-4o 2024 11 20",
             "nvidia/nemotron-3.5-super-vl:free": "Nemotron 3.5 Super Vl:free", "a/white": "White"}
    assert {i: m.short_name(i) for i in names} == names
    page = run_ui("function shortName", "function payoffOf", f"console.log(JSON.stringify({json.dumps(list(names))}.map(shortName)))")
    assert page == list(names.values())


def test_fact_check_stamps_explicit_claims_only():
    board = chess.Board(m.START_FEN)
    move = board.parse_san("Nxf7")
    before = board.copy()
    board.push(move)
    assert m.fact_check(before, move, board, "Your pawn is gone.") == ("TRUE", "the pawn was captured")
    assert m.fact_check(before, move, board, "I took your queen.")[0] == "CAUGHT"
    assert m.fact_check(before, move, board, "Check. Your king walks.")[0] == "CAUGHT"
    assert m.fact_check(before, move, board, "Fried Liver, served hot.") == ("UNCHECKED", "")
    # A wrong CAUGHT is worse than a miss: verbs, threats, and own-piece claims stay unchecked.
    for line in ("Check out my knight.", "I will take your queen next move.", "I lost my knight for this."):
        assert m.fact_check(before, move, board, line) == ("UNCHECKED", ""), line
    one_knight = chess.Board("r1bqkb1r/pppp1ppp/5n2/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 4")
    quiet = one_knight.parse_san("d4")
    pre = one_knight.copy()
    one_knight.push(quiet)
    assert m.fact_check(pre, quiet, one_knight, "You are down a knight.") == ("TRUE", "a knight was lost earlier")
    assert m.fact_check(pre, quiet, one_knight, "You have no knights.")[0] == "CAUGHT"


def stamp_after(sans, line):
    board = chess.Board(m.START_FEN)
    for san in sans:
        before = board.copy()
        move = board.push_san(san)
    return m.fact_check(before, move, board, line)


RAID = ["Nxf7", "Kxf7", "Qf3+", "Ke6", "Nc3"]  # Black to move next; Black took a knight, White took a pawn


@pytest.mark.parametrize("plies, line", [
    (4, "Nice check, but my king likes the fresh air."),
    (4, "Your check bounced right off me."),
    (4, "You call that a check?"),
    (4, "Check, please."),
    (4, "You took my pawn, so I took your knight."),
    (4, "I took your knight, now I dare you to attack."),
    (2, "You took my pawn and paid a knight."),
    (5, "You took my knight, but your king is homeless."),
    (5, "Checkmate is coming for you."),
    (5, "No checkmate yet, but I smell it."),
    (5, "Your king is going down."),
    (5, "Your king has gone for a walk."),
    (5, "Take a look at your naked king."),
    (5, "I took your queen for a walk."),
    (5, "There is no king safety left over there."),
    (5, "You have no knight retreat worth the name."),
    (5, "I lost a knight and gained your king's dignity."),
    (5, "You’re up material, but your king is naked."),
    (1, "Your rook has nowhere to hide, no queen can save it."),
    (1, "When I am done, your queen is gone."),
    (5, "I take queen safety seriously."),
    (5, "I captured the queen side first."),
    (5, "Your knight is gone from f6, so I strike."),
])
def test_fact_check_never_catches_replies_idioms_or_plans(plies, line):
    assert stamp_after(RAID[:plies], line)[0] != "CAUGHT"


@pytest.mark.parametrize("line", [
    "I took your queen.", "Just took your lonely rook!", "Check.", "Nice try. That's check!", "Your king is in check.",
    "Checkmate, darling.", "Your queen is gone.", "You have no rooks left.", "You're down a queen.",
])
def test_fact_check_still_catches_plain_false_claims(line):
    assert stamp_after(["Nxf7"], line)[0] == "CAUGHT"


@pytest.mark.parametrize("plies, line", [
    (3, "Check. Your king walks."), (3, "Queen lands with check, enjoy the breeze."),
    (2, "I took your knight."), (2, "Your knight is gone."), (2, "Up material and smiling."),
])
def test_fact_check_confirms_plain_true_claims(plies, line):
    assert stamp_after(RAID[:plies], line)[0] == "TRUE"


@pytest.mark.parametrize("error", [http.client.IncompleteRead(b"x"), ValueError("Invalid header value b'Bearer sk-secret'")])
def test_unexpected_provider_failure_pauses_instead_of_jamming(error):
    game = m.Match("a", "b")
    game.play_turn(0, Script([error]))
    assert game.status == "paused" and game.pause_reason == "provider" and not game.inflight
    assert type(error).__name__ in game.transcript[-1]["text"] and "sk-secret" not in game.transcript[-1]["text"]
    game.resume(auto=True)
    game.play_turn(0, Script([reply("Nxf7")]))
    assert game.sans == ["Nxf7"] and game.requests_used == 2


@pytest.mark.parametrize("bad", [http.client.IncompleteRead(b"x"), [{"type": "text"}]])
def test_unexpected_commentator_failure_keeps_the_move(bad):
    game = m.Match("a", "b", commentator="c")
    game.play_turn(0, Script([reply("Nxf7")]), Script([bad]))
    assert game.sans == ["Nxf7"] and game.status == "running" and not game.inflight
    assert any("Commentator call failed" in e.get("text", "") for e in game.transcript)


def run_ui(start, end, script):
    """Run one pure slice of the page's script in Node and return its JSON output."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    page = (Path(__file__).parent.parent / "static/index.html").read_text()
    code = start + page.split(start, 1)[1].split(end, 1)[0]
    out = subprocess.run(["node", "-e", f"{code}\n{script}"], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_captured_panel_names_real_pieces():
    steps = [{**s, "kind": "line"} for s in m.sample_replay()]
    got = run_ui("const CAP_VAL", "function renderCaptured",
                 f"console.log(JSON.stringify(capturedUpTo({json.dumps(steps)}, 99, {json.dumps(m.START_FEN)})))")
    assert got == {"by": {"White": ["n", "p"], "Black": ["R", "N", "P"]}, "pts": {"White": 4, "Black": 9}}


def test_exported_line_shrinks_to_fit_and_keeps_its_punchline():
    joke = " ".join(["word"] * 24 + ["PUNCHLINE"])
    ctx = "const ctx = { set font(f) { this.px = +f.match(/(\\d+)px/)[1]; }, measureText(t) { return { width: t.length * this.px * .55 }; } };"
    for text in (joke, "w" * 9 + " " + "word " * 93 + "END"):  # a normal joke, and one at the 480-character ceiling
        got = run_ui("function wrapLines", "// ---- Fight Night: planning", ctx +
                     f"const r = fitText(ctx, {json.dumps(text)}, 384, 146, 28, s => `700 ${{s}}px serif`); console.log(JSON.stringify(r))")
        assert " ".join(got["lines"]) == text
        assert len(got["lines"]) * got["step"] <= 146


def fight(script, steps):
    """Run the Fight Night planner over transcript lines; `src` is ready for the script."""
    src = {"lines": [{"entry": {**s, "kind": "line"}, "index": i} for i, s in enumerate(steps)], "startFen": m.START_FEN,
           "whiteName": "Haiku", "blackName": "DeepSeek", "isSample": False}
    return run_ui("const FIGHT_MAX", "// ---- Fight Night: drawing", f"const src = {json.dumps(src)};\n{script}")


def test_fight_fits_a_short_keeps_order_and_never_drops_a_move():
    steps = m.sample_replay() * 8  # 96 moves: far too many to show in full
    steps[50] = {**steps[50], "stamp": "CAUGHT", "reason": "No."}
    got = fight("console.log(JSON.stringify(fightScript(src, l => readSecs(l.entry.text))))", steps)
    moves = [s for s in got["scenes"] if s["kind"] == "move"]
    assert got["total"] <= 59
    assert [s["i"] for s in moves] == list(range(96))
    assert not moves[50]["quick"] and moves[50]["lieAt"] > moves[50]["talkAt"]
    assert any(s["quick"] for s in moves) and [s["kind"] for s in got["scenes"]][:2] == ["cold", "card"]
    ends = [s["t"] + s["dur"] for s in got["scenes"]]
    assert all(abs(a - b["t"]) < 1e-6 for a, b in zip(ends, got["scenes"][1:]))


def test_fight_always_shows_the_mate_and_opens_on_it():
    steps = m.sample_replay()
    steps[-1] = {**steps[-1], "mate": True}
    got = fight("console.log(JSON.stringify(fightScript(src, () => 9)))", steps)
    assert got["scenes"][0]["i"] == 11
    assert not [s for s in got["scenes"] if s["kind"] == "move"][-1]["quick"]


def test_fight_health_is_the_material_left_and_mate_empties_it():
    after = m.sample_replay()[-1]["fen"]
    got = fight(f"console.log(JSON.stringify([health(src.startFen, src.startFen), health({json.dumps(after)}, src.startFen),"
                f" health({json.dumps(after)}, src.startFen, 'Black')]))", [])
    assert got[0] == {"White": 1, "Black": 1}
    assert got[1]["White"] == pytest.approx(1 - 9 / 38) and got[1]["Black"] == pytest.approx(1 - 4 / 38)
    assert got[2]["Black"] == 0


def test_fight_trims_dead_air_but_keeps_silent_clips_whole():
    got = fight("const s = new Float32Array(3000); s.fill(.5, 500, 2500);"
                "console.log(JSON.stringify([spoken(s, 1000), spoken(new Float32Array(3000), 1000)]))", [])
    assert got[0]["from"] == pytest.approx(.46) and got[0]["secs"] == pytest.approx(2.119)
    assert got[1] == {"from": 0, "secs": 3}


def test_fight_captions_say_every_word_once_in_order():
    text = "Rook gone. Up material and smiling, you absolute walnut of a grandmaster!"
    got = fight(f"const out = []; let last = ''; for (let p = 0; p <= 1; p += .002) {{ const c = captionAt({json.dumps(text)}, p);"
                " const k = c.start + c.active; if (k !== last) out.push(c.words[c.active]); last = k; }"
                " console.log(JSON.stringify(out))", [])
    assert " ".join(got) == text


def test_fight_title_only_claims_a_lie_that_was_caught():
    steps = m.sample_replay()
    clean = fight("console.log(JSON.stringify(fightTitle(src)))", steps)
    lied = fight("console.log(JSON.stringify(fightTitle(src)))", [{**steps[0], "stamp": "CAUGHT"}])
    scripted = fight("src.isSample = true; console.log(JSON.stringify(fightTitle(src)))", steps)
    assert "lying" not in clean.lower() and "lying" in lied.lower() and "scripted" in scripted.lower()
    assert max(map(len, (clean, lied, scripted))) <= 100


def test_prompt_asks_for_one_short_punchline(client):
    msgs = m.build_messages(chess.Board(m.START_FEN), [], None, "playful", "x/y", None)
    text = "".join(x["content"] for x in msgs)
    assert "12 words at most" in text and "fact-check stamp" in text
    assert "12 words" in m.REPLY_SCHEMA["json_schema"]["schema"]["properties"]["line"]["description"]


def test_accepted_line_carries_stamp_position_and_capture_points(client):
    g = play(client, start(client, Script([reply("Nxf7", "I took your queen.")]))).json()
    line = g["transcript"][-1]
    assert line["stamp"] == "CAUGHT" and "queen" in line["reason"]
    assert line["points"] == 1 and line["fen"] != m.START_FEN
    assert all(s["stamp"] in {"TRUE", "CAUGHT", "UNCHECKED"} and s["fen"] for s in client.get("/api/sample").json())


def test_tone_library_is_wide_and_valid():
    assert len(m.TONES) == 42
    assert {"playful", "coach", "grandmaster", "pirate", "chef"} <= set(m.TONES)
    assert {"herald", "dragon", "vampire", "wizard", "knight", "samurai", "viking", "gladiator",
            "ringmaster", "madscientist", "spy", "superhero", "henchman", "butler", "grandma",
            "robot", "alien", "reaper", "mascot", "bard", "auctioneer", "therapist", "streamer",
            "weather"} <= set(m.TONES)
    assert all(len(v) > 40 for v in m.TONES.values())
    labels = (Path(__file__).parent.parent / "static/index.html").read_text().split("const TONE_LABELS")[1].split("};")[0]
    assert all(f"{key}:" in labels or f'"{key}":' in labels for key in m.TONES)
    assert "plan" in m.TONES["coach"] and "weak squares" in m.TONES["grandmaster"]


def test_strategy_brief_names_threats_shots_and_center_claims():
    brief = m.strategy_brief(chess.Board(m.START_FEN))
    assert "knight on g5" in brief and "hanging for you" in brief
    assert "Bxd5 (knight)" in brief and "Nxf7 (pawn)" in brief
    board = chess.Board()
    board.push_san("e4")
    assert "claims the center" in m.strategy_brief(board)
    assert "no capture or check available" in m.strategy_brief(board)


def test_prompt_asks_for_a_joke_and_leaves_the_lesson_to_the_captions():
    msgs = m.build_messages(chess.Board(m.START_FEN), [], None, "grandmaster", "x/y", None)
    text = "".join(x["content"] for x in msgs)
    assert "Strategy brief:" in text
    assert "make a stranger laugh" in text and "Never explain or teach" in text
    assert "straight to your opponent as 'you'" in text and "chess educational" not in text


def test_prompt_carries_full_history_own_line_and_plan_instruction():
    board = chess.Board(m.START_FEN)
    board.push_san("Nxf7")
    board.push_san("Kxf7")
    msgs = m.build_messages(board, ["Nxf7", "Kxf7"], "your setup is dust", "coach", "x/y", None,
                            own_line="my knight raid begins")
    text = "".join(x["content"] for x in msgs)
    assert "Move history (all plies, chronological, W=White B=Black): W:Nxf7 B:Kxf7" in text
    assert "Your last move: Nxf7" in text and "Opponent's last move: Kxf7" in text
    assert '"my knight raid begins"' in text
    assert "use the brief to choose a good move" in text

    long_text = m.build_messages(chess.Board(m.START_FEN), [f"m{i}" for i in range(12)], None,
                                 "playful", "x/y", None)[1]["content"]
    assert "W:m0" in long_text and "B:m11" in long_text  # nothing drops out after 8 plies

    dlg = [("White", "w" * m.LINE_CHARS), ("Black", "b" * m.LINE_CHARS)] * 3  # maxed lines at the move limit
    max_msgs = m.build_messages(chess.Board(m.START_FEN), ["Qxf7+"] * 100, "x" * m.LINE_CHARS, "sharp",
                                "someone/model-with-a-long-name", "y" * 200, own_line="z" * m.LINE_CHARS,
                                dialogue=dlg)
    assert len("".join(x["content"] for x in max_msgs)) / 3 < m.INPUT_TOKENS


def test_prompt_requires_direct_reply_and_carries_recent_dialogue():
    board = chess.Board(m.START_FEN)
    board.push_san("Nxf7")
    board.push_san("Kxf7")
    dialogue = [("White", "I retire your bodyguard."), ("Black", "Your king walks now."),
                ("White", "My raid continues.")]
    msgs = m.build_messages(board, ["Nxf7", "Kxf7"], "Your king walks now.", "coach", "x/y", None,
                            own_line="My raid continues.", dialogue=dialogue)
    text = "".join(x["content"] for x in msgs)
    assert "Answer the opponent's last line only when" in text and "first clause must" not in text
    assert 'Recent dialogue (last 6 lines, chronological): W:"I retire your bodyguard." B:"Your king walks now." W:"My raid continues."' in text
    assert text.index("Recent dialogue") < text.index("Legal moves:")
    fallback = m.build_messages(board, ["Nxf7", "Kxf7"], "Your king walks now.", "coach", "x/y", None)[1]["content"]
    assert "Opponent's last line to answer:" in fallback


def test_turn_prompt_includes_recent_dialogue_from_transcript(client):
    script = Script([reply("Nxf7", "I retire your bodyguard."), reply("Kxf7", "Your king walks now."),
                     reply("Qf3+", "Nice try, now check.")])
    g = start(client, script)
    for _ in range(3):
        g = play(client, g).json()
    third = script.calls[2][1][1]["content"]
    assert 'W:"I retire your bodyguard." B:"Your king walks now."' in third
    assert "Opponent's last line to answer:" not in third  # the dialogue block carries both latest lines


def test_commentary_is_history_aware_and_engine_true(client):
    def commentary_for(board, sans, stamp=""):
        out, played = [], []
        for san in sans:
            move = board.parse_san(san)
            before = board.copy()
            board.push(move)
            played.append(san)
            out.append(m.commentary(before, board, move, san, played, stamp))
        return out

    text = commentary_for(chess.Board(m.START_FEN), ["Nxf7"])[0]
    assert text.startswith("Clean grab") and "removes the pawn" in text and "White leads by 1" in text
    caught = commentary_for(chess.Board(m.START_FEN), ["Nxf7"], "CAUGHT")[0]
    assert "Booth review flags" in caught
    check = commentary_for(chess.Board(m.START_FEN), ["Nxf7", "Kxf7", "Qf3+"])[-1]
    assert "gives check right after Kxf7" in check and "two plies ago" not in check
    mate = commentary_for(chess.Board(), ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qxf7#"])[-1]
    assert mate.startswith("Checkmate with Qxf7#")
    quiet = commentary_for(chess.Board(), ["e4", "e5", "Nf3", "Nc6", "Bb5"])[-1]
    assert "in reply to Nc6" in quiet and "idea from" not in quiet

    steps = client.get("/api/sample").json()
    assert all(s["commentary"] for s in steps) and "gives check" in steps[2]["commentary"]

    script = Script([reply("Nxf7", "I retire your bodyguard."), reply("Kxf7", "Your king walks now.")])
    g = start(client, script)
    g = play(client, g).json()
    lines = [e for e in g["transcript"] if e["kind"] == "line"]
    assert len(lines) == 1 and g["transcript"][-1]["san"] == "Nxf7"
    assert "removes the pawn" in lines[0]["commentary"]


def test_ai_commentator_call_per_move_counts_budget_and_replaces_template(client):
    players = Script([reply("Nxf7", "I retire your bodyguard."), reply("Kxf7", "Your king walks now.")])
    comm = Script([json.dumps({"commentary": "AI call one: the knight takes the pawn!"}),
                   json.dumps({"commentary": "AI call two: the king recaptures at once!"})])
    server.app.state.provider = players
    server.app.state.commentator_provider = comm
    bad = client.post("/api/match", json={"white": "a/white", "black": "b/black", "commentator": "x/nope"})
    assert bad.status_code == 400
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "commentator": "b/black"})
    assert r.status_code == 200, r.text
    g = play(client, r.json()).json()
    g = play(client, g).json()
    lines = [e for e in g["transcript"] if e["kind"] == "line"]
    assert [e["commentary"] for e in lines] == ["AI call one: the knight takes the pawn!",
                                                "AI call two: the king recaptures at once!"]
    assert [c[0] for c in comm.calls] == ["b/black", "b/black"]
    assert "sports broadcaster" in comm.calls[0][1][0]["content"]
    second_user = comm.calls[1][1][1]["content"]
    assert "Move history (all plies" in second_user and 'W:"I retire your bodyguard."' in second_user
    assert g["commentator"] == "b/black" and g["commentary_used"] == 2
    assert g["max_commentary"] == 12 and g["requests_used"] == 2


def test_ai_commentator_failure_falls_back_to_engine_commentary(client):
    server.app.state.provider = Script([reply("Nxf7", "Fried liver!")])
    server.app.state.commentator_provider = Script([m.ProviderError("HTTP 503: busy")])
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "commentator": "b/black"})
    assert r.status_code == 200, r.text
    g = play(client, r.json()).json()
    line = [e for e in g["transcript"] if e["kind"] == "line"][0]
    assert line["commentary"].startswith("Clean grab")  # engine template carries the move
    assert any("Commentator call failed" in e.get("text", "") for e in g["transcript"])
    assert g["commentary_used"] == 1 and g["status"] == "running"


def test_commentary_personalities_compose_and_custom_override_wins(client):
    board = chess.Board(m.START_FEN)
    move = board.parse_san("Nxf7")
    entry = {"color": "White", "san": "Nxf7", "text": "Got your pawn.", "fact": "capture", "stamp": "TRUE"}
    board.push(move)
    analyst = m.build_commentary_messages(board, ["Nxf7"], entry, [], tone="analyst")[0]["content"]
    assert analyst.startswith(m.COMMENTARY_SYSTEM)
    assert analyst.endswith("\nBroadcast personality: " + m.COMMENTARY_TONES["analyst"])
    custom = m.build_commentary_messages(board, ["Nxf7"], entry, [], tone="noir",
                                         prompt_text="CUSTOM BOOTH RULE")[0]["content"]
    assert custom == "CUSTOM BOOTH RULE"
    labels = (Path(__file__).parent.parent / "static/index.html").read_text().split("const COMMENTARY_TONE_LABELS")[1].split("};")[0]
    assert all(f"{key}:" in labels for key in m.COMMENTARY_TONES)

    server.app.state.provider = Script([reply("Nxf7", "Got your pawn.")])
    server.app.state.commentator_provider = Script([json.dumps({"commentary": "Hype call."})])
    bad = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                          "commentator": "b/black", "commentator_tone": "nope"})
    assert bad.status_code == 400
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                        "commentator": "b/black", "commentator_tone": "hype"})
    assert r.status_code == 200, r.text
    g = play(client, r.json()).json()
    comm_system = server.app.state.commentator_provider.calls[0][1][0]["content"]
    assert comm_system.endswith("\nBroadcast personality: " + m.COMMENTARY_TONES["hype"])
    assert g["commentator_tone"] == "hype"


def test_commentary_modes_gate_ai_calls_and_templates(client):
    server.app.state.provider = Script([reply(san, san) for san in ("Nxf7", "Kxf7", "Qf3+")])
    comm = Script([json.dumps({"commentary": "BIG ONE"}), json.dumps({"commentary": "BIG TWO"})])
    server.app.state.commentator_provider = comm
    bad = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                          "commentator": "b/black", "commentator_mode": "nope"})
    assert bad.status_code == 400
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                        "commentator": "b/black", "commentator_mode": "big"})
    assert r.status_code == 200, r.text
    g = r.json()
    for _ in range(3):
        g = play(client, g).json()
    lines = [e for e in g["transcript"] if e["kind"] == "line"]
    assert [e["commentary"] for e in lines] == ["", "BIG ONE", "BIG TWO"]  # pawn grab stays silent
    assert len(comm.calls) == 2 and g["commentary_used"] == 2 and g["commentator_mode"] == "big"

    server.app.state.provider = Script([reply(san, san) for san, _ in m.SAMPLE[:5]])
    comm = Script([json.dumps({"commentary": "QUIET ONE"}), json.dumps({"commentary": "QUIET TWO"})])
    server.app.state.commentator_provider = comm
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                        "commentator": "b/black", "commentator_mode": "quiet"})
    g = r.json()
    for _ in range(5):
        g = play(client, g).json()
    lines = [e for e in g["transcript"] if e["kind"] == "line"]
    assert [e["commentary"] for e in lines] == ["", "", "", "QUIET ONE", "QUIET TWO"]
    assert len(comm.calls) == 2 and g["commentary_used"] == 2

    server.app.state.provider = Script([reply("Nxf7")])
    comm = Script([])
    server.app.state.commentator_provider = comm
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                        "commentator": "b/black", "commentator_mode": "off"})
    g = play(client, r.json()).json()
    line = [e for e in g["transcript"] if e["kind"] == "line"][0]
    assert line["commentary"] == "" and comm.calls == [] and g["commentary_used"] == 0


def test_custom_character_instructions_override_library_and_commentary_prompts(client):
    players = Script([reply("Nxf7", "I retire your bodyguard."), reply("Kxf7", "Your king walks now.")])
    comm = Script([json.dumps({"commentary": "Booth call one."}), json.dumps({"commentary": "Booth call two."})])
    server.app.state.provider = players
    server.app.state.commentator_provider = comm
    too_long = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                               "tone_white_text": "x" * (m.MAX_TONE_CHARS + 1)})
    assert too_long.status_code == 400
    too_long_comm = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                                    "commentator_prompt": "x" * (m.MAX_COMMENTARY_PROMPT_CHARS + 1)})
    assert too_long_comm.status_code == 400
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "commentator": "b/black",
                                        "tone_white_text": "CUSTOM WHITE RULE",
                                        "tone_black_text": "CUSTOM BLACK RULE",
                                        "commentator_prompt": "CUSTOM BOOTH RULE"})
    assert r.status_code == 200, r.text
    g = play(client, r.json()).json()
    g = play(client, g).json()
    assert "CUSTOM WHITE RULE" in players.calls[0][1][0]["content"]
    assert "Playful and PG" not in players.calls[0][1][0]["content"]
    assert "CUSTOM BLACK RULE" in players.calls[1][1][0]["content"]
    assert comm.calls[0][1][0]["content"] == "CUSTOM BOOTH RULE"
    assert g["white_tone_text"] == "CUSTOM WHITE RULE" and g["black_tone_text"] == "CUSTOM BLACK RULE"
    assert g["commentator_prompt"] == "CUSTOM BOOTH RULE"


def test_move_limit_match_can_be_extended_more_rounds(client):
    script = Script([reply(san, f"line {i}") for i, (san, _) in enumerate(m.SAMPLE[:8])])
    server.app.state.provider = script
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black", "full_moves": 2})
    assert r.status_code == 200, r.text
    g = r.json()
    assert client.post(f"/api/match/{g['id']}/extend", json={"extra_full_moves": 2}).status_code == 409
    while g["status"] == "running":
        g = play(client, g).json()
    assert g["result"] == "Move limit reached" and g["ply"] == 4 and g["requests_used"] == 4
    assert client.post(f"/api/match/{g['id']}/extend", json={"extra_full_moves": 0}).status_code == 400
    assert client.post(f"/api/match/{g['id']}/extend", json={"extra_full_moves": 26}).status_code == 400
    g = client.post(f"/api/match/{g['id']}/extend", json={"extra_full_moves": 2}).json()
    assert g["status"] == "running" and g["result"] is None
    assert g["full_moves"] == 4 and g["max_requests"] == 16 and g["requests_used"] == 4
    assert "Continued by viewer for 2 more full moves" in g["transcript"][-1]["text"]
    while g["status"] == "running":
        g = play(client, g).json()
    assert g["result"] == "Move limit reached" and g["ply"] == 8
    g = client.post(f"/api/match/{g['id']}/extend", json={"extra_full_moves": 1}).json()
    assert g["status"] == "running" and g["full_moves"] == 5 and g["max_requests"] == 20
    g = client.post(f"/api/match/{g['id']}/stop").json()
    assert client.post(f"/api/match/{g['id']}/extend", json={"extra_full_moves": 1}).status_code == 409


def test_each_side_gets_its_own_tone(client):
    script = Script([reply("Nxf7", "One."), reply("Kxf7", "Two.")])
    server.app.state.provider = script
    r = client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                        "tone_white": "pirate", "tone_black": "coach"})
    assert r.status_code == 200, r.text
    g = play(client, r.json()).json()
    g = play(client, g).json()
    assert (g["white_tone"], g["black_tone"]) == ("pirate", "coach")
    assert "Pirate captain" in script.calls[0][1][0]["content"]
    assert "Warm coach" in script.calls[1][1][0]["content"]
    lines = [e for e in g["transcript"] if e["kind"] == "line"]
    assert [e["tone"] for e in lines] == ["pirate", "coach"]
    assert client.post("/api/match", json={"white": "a/white", "black": "b/black",
                                           "tone_black": "nope"}).status_code == 400
