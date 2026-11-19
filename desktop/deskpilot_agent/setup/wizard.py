"""`deskpilot setup`: pick free LLM providers, store keys in Keychain, test a tool call."""
from __future__ import annotations

import asyncio
import webbrowser

import httpx
from rich.console import Console
from rich.prompt import Confirm, Prompt

from ..agent.llm import DEFAULT_PROVIDERS, build_router
from ..config import Settings, set_secret

console = Console()

KEY_PAGES = {
    "gemini": "https://aistudio.google.com/apikey",
    "groq": "https://console.groq.com/keys",
    "openrouter": "https://openrouter.ai/keys",
}

TEST_TOOL = [{"type": "function", "function": {
    "name": "get_time", "description": "Get the current time",
    "parameters": {"type": "object", "properties": {}}}}]


def ollama_running() -> bool:
    try:
        return httpx.get("http://localhost:11434/api/tags", timeout=1.5).status_code == 200
    except httpx.HTTPError:
        return False


def run_wizard() -> None:
    s = Settings.load()
    console.rule("[bold]DeskPilot setup")
    console.print("DeskPilot uses free LLM tiers by default. You can add several — "
                  "if one hits its rate limit, the next one is used.\n")
    console.print("[yellow]Note:[/] free API tiers may log prompts. Use Private mode (Ollama only) "
                  "for sensitive work.\n")

    chosen = []
    for p in DEFAULT_PROVIDERS:
        if not p.needs_key:
            if ollama_running():
                if Confirm.ask(f"Ollama detected. Use local model [cyan]{p.model}[/]?", default=True):
                    chosen.append(p)
            else:
                console.print("[dim]Ollama not running — skip (install from ollama.com for offline/private mode).[/]")
            continue
        if Confirm.ask(f"Add [cyan]{p.name}[/] ({p.model})?", default=p.name in ("gemini", "groq")):
            if Confirm.ask("  Open the page to get a free key?", default=True):
                webbrowser.open(KEY_PAGES[p.name])
            key = Prompt.ask("  Paste API key", password=True)
            if key.strip():
                set_secret(f"llm_key:{p.name}", key.strip())
                chosen.append(p)

    if not chosen:
        console.print("[red]No provider configured.[/] Re-run `deskpilot setup`.")
        return

    s.providers = chosen
    s.private_mode = Confirm.ask("Enable Private mode (local models only)?", default=False)
    s.save()
    console.print("\nTesting tool calling…")
    asyncio.run(_test(s))


async def _test(s: Settings) -> None:
    router = build_router(s)
    try:
        r = await router.acompletion(model="agent", tools=TEST_TOOL, tool_choice="auto",
                                     messages=[{"role": "user", "content": "What time is it? Use the tool."}])
        msg = r.choices[0].message
        ok = bool(getattr(msg, "tool_calls", None))
        console.print(("[green]✓ Tool calling works[/]" if ok else
                       "[yellow]! Model answered without a tool call — it may be weak at agent tasks[/]")
                      + f" (model: {r.model})")
    except Exception as e:
        console.print(f"[red]✗ Test failed:[/] {e}")
