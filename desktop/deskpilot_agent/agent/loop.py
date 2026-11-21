"""Tool-calling agent loop: stream text, gate risky tools on phone approval, honour cancel."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from litellm import Router

from ..approvals import ApprovalBroker, audit
from ..config import Settings
from ..tools import Registry, ToolResult
from .llm import complete
from .prompts import system_prompt

log = logging.getLogger(__name__)
Send = Callable[..., Awaitable[None]]


class Agent:
    def __init__(self, settings: Settings, router: Router, tools: Registry, send: Send, approvals: ApprovalBroker):
        self.settings = settings
        self.router = router
        self.tools = tools
        self.send = send
        self.approvals = approvals
        self.history: list[dict] = [{"role": "system", "content": system_prompt()}]
        self._task: asyncio.Task | None = None
        self._calls: dict[str, str] = {}  # call_id -> tool name (for "remember" approvals)

    # ---- public API used by the runtime ----
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, text: str, session_id: str | None) -> None:
        self._task = asyncio.create_task(self._run(text, session_id))

    def cancel(self) -> None:
        self.approvals.cancel_all()
        if self._task and not self._task.done():
            self._task.cancel()

    def tool_name_for(self, call_id: str) -> str | None:
        return self._calls.get(call_id)

    # ---- the loop ----
    async def _run(self, text: str, sid: str | None) -> None:
        self.history.append({"role": "user", "content": text})
        self._extras: dict = {}  # reply buttons / hand-over requested by meta tools this turn
        self._grants: set[str] = set()  # approval scopes the user granted for this task, e.g. "ui:Spotify"
        self._failures: dict[str, int] = {}  # identical failing calls this task (to stop retry loops)
        final_text, model = "", ""
        try:
            for _ in range(self.settings.max_agent_steps):
                await self.send("agent.status", {"state": "thinking"}, sid)
                msg, model = await self._llm_turn(sid)
                self.history.append(msg)
                final_text = msg.get("content") or final_text
                calls = msg.get("tool_calls") or []
                if not calls:
                    break
                for call in calls:
                    await self._handle_call(call, sid)
            else:
                final_text += "\n\n(Stopped: step limit reached.)"
            await self.send("chat.agent.done", {"text": final_text, "model": model, **self._extras}, sid)
        except asyncio.CancelledError:
            self._close_dangling_calls()
            await self.send("chat.agent.done", {"text": "Stopped.", "model": model}, sid)
        except Exception as e:
            log.exception("agent failed")
            self._close_dangling_calls()
            await self.send("error", {"code": "agent_error", "message": str(e)[:300]}, sid)
        finally:
            await self.send("agent.status", {"state": "idle"}, sid)
            self._trim_history()

    async def _llm_turn(self, sid: str | None) -> tuple[dict, str]:
        """Run one streamed completion; forward text deltas; assemble tool calls."""
        stream = await complete(self.router, self.history, self.tools.schemas())
        content, model = "", ""
        calls: dict[int, dict] = {}
        async for chunk in stream:
            model = getattr(chunk, "model", model) or model
            delta = chunk.choices[0].delta
            if getattr(delta, "content", None):
                content += delta.content
                await self.send("chat.agent.delta", {"text": delta.content}, sid)
            for tc in getattr(delta, "tool_calls", None) or []:
                slot = calls.setdefault(tc.index, {"id": "", "type": "function",
                                                   "function": {"name": "", "arguments": ""}})
                if tc.id:
                    slot["id"] = tc.id
                if tc.function and tc.function.name:
                    slot["function"]["name"] += tc.function.name
                if tc.function and tc.function.arguments:
                    slot["function"]["arguments"] += tc.function.arguments
        msg: dict = {"role": "assistant", "content": content or None}
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
        return msg, model

    async def _handle_call(self, call: dict, sid: str | None) -> None:
        call_id, name = call["id"], call["function"]["name"]
        self._calls[call_id] = name
        tool = self.tools.get(name)
        try:
            args = json.loads(call["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            return self._tool_reply(call_id, "Invalid JSON arguments; fix and retry.")
        if tool is None:
            return self._tool_reply(call_id, f"Unknown tool {name!r}.")

        sig = f"{name}:{json.dumps(args, sort_keys=True)}"
        if self._failures.get(sig, 0) >= 2:
            # models sometimes retry the same broken call over and over: refuse a third identical attempt
            return self._tool_reply(call_id, "This exact call already failed twice. Don't repeat it: use a different "
                                    "tool or approach, or tell the user it can't be done and why.")
        risk = tool.risk_for(args)
        hidden = tool.ui_hidden
        if not hidden:
            await self.send("tool.call", {"call_id": call_id, "name": name, "args": args, "risk": risk}, sid)

        approved = True
        scope = tool.approval_scope(args)
        if risk != "low" and not (scope and risk != "high" and scope in self._grants):
            reason = tool.approval_reason(args) or f"Agent wants to run {name}"
            approved = await self.approvals.request(call_id, name, args, risk, reason=reason, session_id=sid)
            if approved and scope and risk != "high":
                self._grants.add(scope)  # e.g. allow ui_*/AppleScript in Spotify for the rest of this task
        if not approved:
            audit({"tool": name, "args": args, "risk": risk, "approved": False})
            await self.send("tool.result", {"call_id": call_id, "ok": False, "summary": "denied"}, sid)
            return self._tool_reply(call_id, "The user DENIED this action. Do not retry it.")

        if not hidden:
            await self.send("agent.status", {"state": "running_tool", "detail": name}, sid)
        try:
            result = await tool.run(**args)
        except TypeError as e:
            return self._tool_reply(call_id, f"Bad arguments: {e}")
        except Exception as e:  # a broken tool shouldn't kill the whole turn
            log.exception("tool %s failed", name)
            result = ToolResult(False, f"{type(e).__name__}: {e}", "error")
        self._extras.update(result.meta)
        if not result.ok:
            self._failures[sig] = self._failures.get(sig, 0) + 1
        if not hidden:
            entry = {"tool": name, "args": args, "risk": risk, "approved": True, "ok": result.ok,
                     "summary": result.summary}
            if not result.ok:  # keep the reason so failures can be diagnosed from the log
                entry["detail"] = result.output[:300]
            audit(entry)
            await self.send("tool.result", {"call_id": call_id, "ok": result.ok, "summary": result.summary}, sid)
        self._tool_reply(call_id, result.for_llm())

    def _tool_reply(self, call_id: str, content: str) -> None:
        self.history.append({"role": "tool", "tool_call_id": call_id, "content": content})

    def _close_dangling_calls(self) -> None:
        """After a cancel/error, answer tool calls left without a result.

        OpenAI-style providers reject a history where an assistant tool call has no matching tool message,
        so without this every later turn would fail until restart.
        """
        answered = {m.get("tool_call_id") for m in self.history if m.get("role") == "tool"}
        for m in reversed(self.history):
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for c in m["tool_calls"]:
                    if c["id"] not in answered:
                        self._tool_reply(c["id"], "Cancelled by the user before this ran.")
                break

    def _trim_history(self, keep: int = 40) -> None:
        """Keep the system prompt + recent turns, never splitting a tool call from its result."""
        if len(self.history) <= keep:
            return
        tail = self.history[-keep:]
        while tail and tail[0]["role"] == "tool":
            tail.pop(0)
        self.history = [self.history[0], *tail]
