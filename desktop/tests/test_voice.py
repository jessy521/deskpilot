from types import SimpleNamespace

import pytest

from deskpilot_agent import voice
from deskpilot_agent.config import Settings


@pytest.fixture
def keys(monkeypatch):
    store = {}
    monkeypatch.setattr(voice, "get_secret", lambda name: store.get(name))
    monkeypatch.setattr(voice, "_hints", lambda: "")
    return store


def gemini_reply(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


async def test_groq_whisper_preferred_when_key_set(keys, monkeypatch):
    keys["llm_key:groq"] = "g"
    keys["llm_key:gemini"] = "m"
    calls = []

    async def fake_tx(**kw):
        calls.append(kw["model"])
        return SimpleNamespace(text=" open chrome ")

    monkeypatch.setattr(voice.litellm, "atranscription", fake_tx)
    assert await voice.transcribe(Settings(), b"abc") == ("open chrome", "whisper (groq)")
    assert calls == ["groq/whisper-large-v3-turbo"]


async def test_falls_back_to_gemini_with_audio_attached(keys, monkeypatch):
    keys["llm_key:gemini"] = "m"
    seen = {}

    async def fake_completion(**kw):
        seen.update(kw)
        return gemini_reply('"Spotify kholo"')

    monkeypatch.setattr(voice.litellm, "acompletion", fake_completion)
    text, engine = await voice.transcribe(Settings(), b"\x00\x01", "audio/mp4")
    assert (text, engine) == ("Spotify kholo", "gemini")
    part = seen["messages"][0]["content"][1]["file"]["file_data"]
    assert part.startswith("data:audio/mp4;base64,") and seen["api_key"] == "m"


async def test_groq_failure_falls_back_to_gemini(keys, monkeypatch):
    keys["llm_key:groq"] = "g"
    keys["llm_key:gemini"] = "m"

    async def broken(**kw):
        raise RuntimeError("rate limited")

    async def fake_completion(**kw):
        return gemini_reply("ok")

    monkeypatch.setattr(voice.litellm, "atranscription", broken)
    monkeypatch.setattr(voice.litellm, "acompletion", fake_completion)
    assert await voice.transcribe(Settings(), b"x") == ("ok", "gemini")


async def test_no_keys_empty_or_too_long_are_clear_errors(keys):
    with pytest.raises(voice.VoiceError, match="no AI key"):
        await voice.transcribe(Settings(), b"x")
    with pytest.raises(voice.VoiceError, match="empty"):
        await voice.transcribe(Settings(), b"")
    with pytest.raises(voice.VoiceError, match="too long"):
        await voice.transcribe(Settings(), b"x" * (voice.MAX_AUDIO_BYTES + 1))


async def test_phrase_clips_send_wav_and_previous_words(keys, monkeypatch):
    keys["llm_key:groq"] = "g"
    seen = {}

    async def fake_tx(**kw):
        seen.update(kw)
        return SimpleNamespace(text="Kesariya chalao")

    monkeypatch.setattr(voice.litellm, "atranscription", fake_tx)
    await voice.transcribe(Settings(), b"RIFF", "audio/wav", context="Spotify kholo aur")
    assert seen["file"][0] == "voice.wav" and seen["file"][2] == "audio/wav"
    assert seen["prompt"].startswith("Spotify kholo aur")


def test_noise_segments_are_dropped():
    segs = [
        {"text": " Mato, Ekrupu, Pt.", "no_speech_prob": 0.82, "avg_logprob": -1.4},
        {"text": " Open Spotify and play Kesariya.", "no_speech_prob": 0.01, "avg_logprob": -0.2},
        {"text": " Pfff", "no_speech_prob": 0.3, "avg_logprob": -1.3},
    ]
    assert voice.keep_speech(segs, "ignored") == "Open Spotify and play Kesariya."
    assert voice.keep_speech([], " plain text ") == "plain text"
