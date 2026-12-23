"""Which AI model the agent uses, as the phone sees and changes it (models.state / models.set).

The order of settings.providers is the order models are tried: the first one with a key is the main model.
The phone can pick the main model among the ones that have a key here; keys themselves are only ever added
on the computer (the Lapwing panel), never sent from the phone.
"""
from __future__ import annotations

from ..config import ProviderConfig, Settings, get_secret
from .llm import DEFAULT_PROVIDERS, _providers

ADD_KEY_HINT = "Add a key on the computer: menu bar icon → Open Lapwing panel… → Models and keys."


def _presets() -> list[dict]:
    from ..panel_api import PROVIDER_PRESETS

    return PROVIDER_PRESETS


def _ready(p: ProviderConfig | dict) -> bool:
    name = p["name"] if isinstance(p, dict) else p.name
    needs_key = p.get("needs_key", True) if isinstance(p, dict) else p.needs_key
    return (not needs_key) or bool(get_secret(f"llm_key:{name}"))


def _label(p: ProviderConfig) -> str:
    return next((x["label"] for x in _presets() if x["model"] == p.model),
                next((x["label"] for x in _presets() if x["name"] == p.name), p.name))


def has_cloud_model(settings: Settings) -> bool:
    """Whether any model that runs in the cloud (not local Ollama) has its key here."""
    return any(p.needs_key and _ready(p) for p in _providers(settings))


def state(settings: Settings) -> dict:
    """What the phone shows: the main model and what it can switch to."""
    providers = _providers(settings)
    main = next((p for p in providers if _ready(p)), None)
    options = []
    for x in _presets():
        if settings.private_mode and x.get("needs_key", True):
            continue
        options.append({"model": x["model"], "label": x["label"], "note": x.get("note", ""),
                        "vision": bool(x.get("supports_vision")), "ready": _ready(x)})
    return {"main": ({"model": main.model, "label": _label(main), "vision": main.supports_vision} if main else None),
            "options": options, "cloud": has_cloud_model(settings),
            "hint": "" if has_cloud_model(settings) else ADD_KEY_HINT}


def set_main(model: str) -> Settings:
    """Make `model` the main model (tried first), keeping the others as fallbacks. Saves the settings."""
    preset = next((x for x in _presets() if x["model"] == model), None)
    if preset is None:
        raise ValueError("unknown model")
    if not _ready(preset):
        raise ValueError(f"{preset['label']} has no key on this computer yet. {ADD_KEY_HINT}")
    s = Settings.load()
    chosen = ProviderConfig(**{k: v for k, v in preset.items() if k in ProviderConfig.model_fields})
    rest = [p for p in (s.providers or DEFAULT_PROVIDERS) if p.name != chosen.name]
    s.providers = [chosen, *rest]
    s.save()
    return s
