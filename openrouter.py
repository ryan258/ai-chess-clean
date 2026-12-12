"""OpenRouter over stdlib urllib. The key is read from the environment and never logged or sent to the browser."""
from __future__ import annotations

import io
import json
import os
import wave
import urllib.error
import urllib.request

from match import COMMENTARY_SCHEMA, OUTPUT_TOKENS, REPLY_SCHEMA, ProviderError

BASE = "https://openrouter.ai/api/v1"
TIMEOUT_S = 45


def key() -> str | None:
    return os.environ.get("OPENROUTER_API_KEY") or None


def _send(path: str, body: dict | None = None, timeout: float = TIMEOUT_S) -> tuple[bytes, str]:
    headers = {"Content-Type": "application/json", "X-Title": "AI Chess Clean"}
    if key():
        headers["Authorization"] = f"Bearer {key()}"
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body else None, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        detail = e.read(300).decode("utf-8", "replace")
        raise ProviderError(f"HTTP {e.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ProviderError(f"network error or timeout ({getattr(e, 'reason', e)})") from None


def _request(path: str, body: dict | None = None, timeout: float = TIMEOUT_S) -> dict:
    data, _ = _send(path, body, timeout)
    try:
        return json.loads(data)
    except json.JSONDecodeError:
        raise ProviderError("provider sent a non-JSON response") from None


# Spectator voices. ponytail: voice list copied from the catalog's supported_voices; refresh if HeyGen changes it.
TTS_MODEL = "heygen/heygen-voice-1-turbo:free"
TTS_VOICES = ["vincent", "nadine", "lucian", "tabitha", "bram", "gareth", "noelle", "meredith", "sabrina", "weston"]


def pcm_to_wav(pcm: bytes, content_type: str) -> bytes:
    """The provider only sends raw 16-bit PCM ('audio/pcm;rate=44100;channels=1'); browsers need a WAV header."""
    params = dict(p.strip().split("=", 1) for p in content_type.split(";")[1:] if "=" in p)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(int(params.get("channels", 1)))
        w.setsampwidth(2)
        w.setframerate(int(params.get("rate", 44100)))
        w.writeframes(pcm)
    return out.getvalue()


def speak(text: str, voice: str) -> bytes:
    """One free text-to-speech request; returns a playable WAV."""
    data, ctype = _send("/audio/speech", {"model": TTS_MODEL, "input": text, "voice": voice, "response_format": "pcm"})
    if not ctype.startswith("audio/pcm") or not data:
        raise ProviderError(f"speech provider sent {ctype or 'nothing'} instead of PCM audio")
    return pcm_to_wav(data, ctype)


def usable(m: dict) -> bool:
    """Structured output supported, reasoning can be turned off, prices known."""
    try:
        priced = float(m["pricing"]["prompt"]) >= 0 and float(m["pricing"]["completion"]) >= 0
    except (KeyError, TypeError, ValueError):
        return False
    return (priced and "structured_outputs" in (m.get("supported_parameters") or [])
            and not (m.get("reasoning") or {}).get("mandatory")
            and "text" in (m.get("architecture") or {}).get("output_modalities", [])
            and ":batch" not in m["id"])


def fetch_catalog() -> list[dict]:
    """One GET of the public model list, filtered to models that can play here."""
    data = _request("/models", timeout=20).get("data", [])
    return sorted(({
        "id": m["id"], "name": m.get("name", m["id"]),
        "prompt": float(m["pricing"]["prompt"]), "completion": float(m["pricing"]["completion"]),
        "reasoning": "reasoning" in (m.get("supported_parameters") or []),
    } for m in data if usable(m)), key=lambda m: m["id"])


def _make_chat(catalog: dict[str, dict], schema: dict):
    def provider(model: str, messages: list[dict]) -> str:
        body = {"model": model, "messages": messages, "max_tokens": OUTPUT_TOKENS,
                "response_format": schema, "provider": {"require_parameters": True}}
        if catalog.get(model, {}).get("reasoning"):
            body["reasoning"] = {"enabled": False}
        data = _request("/chat/completions", body)
        if "error" in data:
            err = data["error"]
            raise ProviderError(str(err.get("message", err) if isinstance(err, dict) else err)[:300])
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise ProviderError("provider reply had no message") from None
    return provider


def make_provider(catalog: dict[str, dict]):
    return _make_chat(catalog, REPLY_SCHEMA)


def make_commentator_provider(catalog: dict[str, dict]):
    return _make_chat(catalog, COMMENTARY_SCHEMA)
