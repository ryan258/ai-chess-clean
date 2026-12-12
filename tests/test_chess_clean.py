"""Offline acceptance tests. A scripted provider stands in for OpenRouter; any real network call fails the run."""
import json
import urllib.request

import chess
import pytest
from fastapi.testclient import TestClient

import app as server
import match as m
import openrouter


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a test tried to reach the network")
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
    assert m.short_name("anthropic/claude-haiku-4-5") == "Claude Haiku.4.5"
    assert m.short_name("openai/gpt-5") == "GPT.5"
    assert m.short_name("a/white") == "White"


def test_fact_check_stamps_explicit_claims_only():
    board = chess.Board(m.START_FEN)
    move = board.parse_san("Nxf7")
    before = board.copy()
    board.push(move)
    assert m.fact_check(before, move, board, "Your pawn is gone.") == ("TRUE", "the pawn was captured")
    assert m.fact_check(before, move, board, "I took your queen.")[0] == "CAUGHT"
    assert m.fact_check(before, move, board, "Check. Your king walks.")[0] == "CAUGHT"
    assert m.fact_check(before, move, board, "Fried Liver, served hot.") == ("UNCHECKED", "")


def test_prompt_asks_for_one_short_punchline(client):
    msgs = m.build_messages(chess.Board(m.START_FEN), [], None, "playful", "x/y", None)
    text = "".join(x["content"] for x in msgs)
    assert "12 words or fewer" in text and "fact-check stamp" in text


def test_accepted_line_carries_stamp_position_and_capture_points(client):
    g = play(client, start(client, Script([reply("Nxf7", "I took your queen.")]))).json()
    line = g["transcript"][-1]
    assert line["stamp"] == "CAUGHT" and "queen" in line["reason"]
    assert line["points"] == 1 and line["fen"] != m.START_FEN
    assert all(s["stamp"] in {"TRUE", "CAUGHT", "UNCHECKED"} and s["fen"] for s in client.get("/api/sample").json())


def test_tone_library_is_wide_and_valid():
    assert len(m.TONES) >= 18
    assert {"playful", "coach", "grandmaster", "pirate", "chef"} <= set(m.TONES)
    assert "plan" in m.TONES["coach"] and "weak squares" in m.TONES["grandmaster"]


def test_strategy_brief_names_threats_shots_and_center_claims():
    brief = m.strategy_brief(chess.Board(m.START_FEN))
    assert "knight on g5" in brief and "hanging for you" in brief
    assert "Bxd5 (knight)" in brief and "Nxf7 (pawn)" in brief
    board = chess.Board()
    board.push_san("e4")
    assert "claims the center" in m.strategy_brief(board)
    assert "no capture or check available" in m.strategy_brief(board)


def test_prompt_demands_funny_educational_strategy_aimed_lines():
    msgs = m.build_messages(chess.Board(m.START_FEN), [], None, "grandmaster", "x/y", None)
    text = "".join(x["content"] for x in msgs)
    assert "Strategy brief:" in text
    assert "hilarious" in text and "chess educational" in text and "one true chess idea" in text


def test_each_side_gets_its_own_tone(client):
    script = Script([reply("Nxf7"), reply("Kxf7")])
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
