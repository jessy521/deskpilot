"""LiteLLM Router over free providers, with automatic fallback on errors/rate limits."""
from __future__ import annotations

import logging

from litellm import Router

from ..config import ProviderConfig, Settings, get_secret

log = logging.getLogger(__name__)

MODEL_GROUP = "agent"

# Sensible free defaults. Model IDs on free tiers change often; keep them in config.yaml.
DEFAULT_PROVIDERS: list[ProviderConfig] = [
    ProviderConfig(name="gemini", model="gemini/gemini-2.5-flash", supports_vision=True),
    ProviderConfig(name="groq", model="groq/llama-3.3-70b-versatile"),
    ProviderConfig(name="openrouter", model="openrouter/openrouter/free"),
    ProviderConfig(name="ollama", model="ollama_chat/qwen3:8b", api_base="http://localhost:11434", needs_key=False),
]


def build_router(settings: Settings) -> Router:
    providers = settings.providers or DEFAULT_PROVIDERS
    if settings.private_mode:
        providers = [p for p in providers if not p.needs_key]

    model_list = []
    for i, p in enumerate(providers):
        params: dict = {"model": p.model}
        if p.api_base:
            params["api_base"] = p.api_base
        if p.needs_key:
            key = get_secret(f"llm_key:{p.name}")
            if not key:
                log.info("skipping provider %s (no API key)", p.name)
                continue
            params["api_key"] = key
        # `order` makes the router try providers in the listed priority
        model_list.append({"model_name": MODEL_GROUP, "litellm_params": {**params, "order": i + 1},
                           "model_info": {"id": p.name}})

    if not model_list:
        raise RuntimeError("No usable LLM provider. Run `deskpilot setup` first.")

    return Router(
        model_list=model_list,
        num_retries=2,
        allowed_fails=2,          # cool down a provider after repeated failures (e.g. 429)
        cooldown_time=60,
        enable_pre_call_checks=True,
    )


async def complete(router: Router, messages: list[dict], tools: list[dict]):
    """Streaming completion. Yields LiteLLM stream chunks."""
    return await router.acompletion(
        model=MODEL_GROUP, messages=messages, tools=tools, tool_choice="auto",
        stream=True, temperature=0.2,
    )
