"""Turn a voice clip recorded on the phone into text, using the laptop's AI providers.

Phone speech recognisers are weak with accents and mixed English/Hindi/Bengali; a multimodal model
(Gemini) or Whisper (Groq) does much better. The clip arrives end-to-end encrypted from the phone; the
text goes back to the phone's message box for the user to check before sending.
"""
from __future__ import annotations

import base64
import logging

import litellm

from .config import Settings, get_secret

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 2_000_000  # ~8 min of 32 kbps AAC; the phone stops at 1 min

PROMPT = (
    "Transcribe this voice message to a computer assistant exactly as spoken. The speaker may mix English, "
    "Hindi and Bengali. Write English words, app and brand names in English; write Hindi or Bengali "
    "romanized (Latin script), the way people type in chat. Fix nothing, add nothing, don't answer it. "
    "Output only the transcript, or an empty string if there is no speech."
)


class VoiceError(Exception):
    pass


def keep_speech(segments: list, fallback: str) -> str:
    """Whisper invents words for noise ("Mato, Ekrupu", "Pfff", "Thank you."). It also reports, per
    segment, how likely it was not speech and how unsure it was: drop the segments that look like noise."""
    if not segments:
        return fallback.strip()
    kept = []
    for seg in segments:
        g = seg if isinstance(seg, dict) else getattr(seg, "__dict__", {})
        no_speech = float(g.get("no_speech_prob") or 0)
        confidence = float(g.get("avg_logprob") or 0)
        if no_speech >= 0.5 or confidence < -1.0:
            log.info("voice: dropped likely noise %r (no_speech=%.2f, logprob=%.2f)", g.get("text"), no_speech,
                     confidence)
            continue
        kept.append(str(g.get("text") or "").strip())
    return " ".join(t for t in kept if t)


def _hints() -> str:
    """Installed app names help the model spell what the user is likely to say ("Spotify", "Xcode")."""
    try:
        from .tools.discovery import installed_apps

        # a short list: long name lists make Whisper loop on garbage ("P P P …")
        common = ("Spotify", "Google Chrome", "Safari", "Notes", "Finder", "Terminal", "Visual Studio Code",
                  "WhatsApp", "Slack", "Mail", "Calendar", "Music", "Photos", "Messages", "Xcode", "Claude")
        installed = {a.name for a in installed_apps()}
        names = [n for n in common if n in installed][:30]
        return " Names that may come up: " + ", ".join(names) + "." if names else ""
    except Exception:
        return ""


async def transcribe(settings: Settings, audio: bytes, mime: str = "audio/mp4",
                     context: str = "") -> tuple[str, str]:
    """Returns (text, engine). Prefers Groq Whisper (fast, made for speech) if a Groq key is set.

    `context` is what the user said just before this clip (the phone sends a long message as phrases,
    transcribed one by one while they talk), so names and wording stay consistent across phrases."""
    context = " ".join(context.split())[-400:]
    if not audio:
        raise VoiceError("empty recording")
    if len(audio) > MAX_AUDIO_BYTES:
        raise VoiceError("recording too long")

    groq = get_secret("llm_key:groq")
    if groq:
        try:
            name = "voice.wav" if "wav" in mime else "voice.m4a"
            # Whisper treats the prompt as the preceding transcript: give it the previous words when we have
            # them, otherwise a few app names
            prompt = context[-400:] if context else _hints()[:400]
            r = await litellm.atranscription(model="groq/whisper-large-v3-turbo", api_key=groq,
                                             file=(name, audio, mime), prompt=prompt,
                                             response_format="verbose_json", temperature=0)
            segments = getattr(r, "segments", None) or (r.get("segments") if isinstance(r, dict) else None)
            return keep_speech(segments or [], r.text or ""), "whisper (groq)"
        except Exception as e:  # fall through to Gemini
            log.warning("voice: groq transcription failed: %s", e)

    gemini_key = get_secret("llm_key:gemini")
    if not gemini_key:
        raise VoiceError("no AI key for voice: add a Gemini or Groq key with `deskpilot setup`")
    model = next((p.model for p in settings.providers if p.name == "gemini"), "gemini/gemini-2.5-flash")
    data = base64.b64encode(audio).decode()
    follow = f' This clip continues right after: "{context}". Transcribe only the new words.' if context else ""
    r = await litellm.acompletion(
        model=model, api_key=gemini_key, temperature=0,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": PROMPT + _hints() + follow},
            {"type": "file", "file": {"file_data": f"data:{mime};base64,{data}"}},
        ]}],
    )
    text = (r.choices[0].message.content or "").strip().strip('"')
    return text, "gemini"
