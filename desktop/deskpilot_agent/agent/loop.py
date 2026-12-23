"""Tool-calling agent loop: stream text, gate risky tools on phone approval, honour cancel."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable

from litellm import Router

from .. import policy
from ..approvals import ApprovalBroker, audit
from ..config import Settings
from ..tools import Registry, ToolResult
from .llm import complete, summarize
from .prompts import system_prompt, task_context

log = logging.getLogger(__name__)
KEEP_RECENT = 12        # messages always kept verbatim when compacting
# History edits break Claude's prompt cache from the edit point on, so they're done in batches: a big trim
# now and then, instead of one small edit on every step.
KEEP_TOOL_OUTPUTS = 2   # most recent tool results always kept in full
TRIM_TO = 0.7           # when over budget, shorten old outputs (oldest first) down to this share of it
MAX_IMAGES = 6          # screenshots kept in a task before older ones are cleared...
KEEP_IMAGES = 2         # ...down to this many
OLD_OUTPUT_CHARS = 600
SUMMARY_TAG = "[Summary of earlier conversation, written by you to save space]"
OLD_IMAGE = "[earlier screenshot removed; call screen_look for a fresh one]"
IMAGE_CHARS = 2000      # what an attached screenshot counts as toward the history budget
RUN_WORDS = re.compile(r"\b(run|execute|launch|start|test)\b", re.I)
# a fenced block that holds source code (not program output like "[0, 1]")
SOURCE_BLOCK = re.compile(r"```[\w+#-]*\n[\s\S]*?\b(def |func |class |import |package |#include|function |fn main|"
                          r"public static|console\.log|print\(|fmt\.Print)", re.I)
TEXT_CALL = re.compile(r"default_api\.|\btool_code\b")  # how Gemini types out a tool call it didn't make
Send = Callable[..., Awaitable[None]]


def _thinking_blocks(chunks: list) -> list[dict]:
    """Claude's thinking blocks (with their signatures) rebuilt from the stream; [] for other providers."""
    if not any(getattr(c.choices[0].delta, "thinking_blocks", None) for c in chunks if c.choices):
        return []
    try:
        from litellm import stream_chunk_builder

        blocks = getattr(stream_chunk_builder(chunks).choices[0].message, "thinking_blocks", None) or []
    except Exception:
        log.warning("couldn't rebuild thinking blocks", exc_info=True)
        return []
    return [{k: v for k, v in dict(b).items() if k != "index"} for b in blocks]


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
        self._images: list[bytes] = []  # screenshots from this round's tool calls, attached after their results
        self._repeats: dict[str, int] = {}
        self._inbox: list[str] = []  # messages the user sent while a task was running
        self._acted = self._nudged = False
        self._finish = ""
        self._grants_by_chat: dict[tuple[str | None, str], set[str]] = {}

    def _chat_grants(self, phone: str | None, sid: str | None) -> set[str]:
        if not sid:  # no chat to remember it for: this task only
            return set()
        key = (phone, sid)
        if key not in self._grants_by_chat and len(self._grants_by_chat) >= 20:
            self._grants_by_chat.pop(next(iter(self._grants_by_chat)))  # oldest chat
        return self._grants_by_chat.setdefault(key, set())

    # ---- public API used by the runtime ----
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, text: str, session_id: str | None, phone: str | None = None) -> None:
        """phone: the paired phone that asked; its permission rules apply to every tool call in this task."""
        self._inbox.clear()
        self._task = asyncio.create_task(self._run(text, session_id, phone))

    def steer(self, text: str) -> None:
        """A message sent while a task runs: the agent reads it before its next step (to correct course, add
        detail or change the plan), instead of the user having to stop and start over."""
        self._inbox.append(text)

    def cancel(self) -> None:
        self._inbox.clear()
        self.approvals.cancel_all()
        if self._task and not self._task.done():
            self._task.cancel()

    def tool_name_for(self, call_id: str) -> str | None:
        return self._calls.get(call_id)

    # ---- the loop ----
    async def _run(self, text: str, sid: str | None, phone: str | None = None) -> None:
        policy.use_phone(phone)  # this task's context only (tools read it, also in asyncio.to_thread)
        system = system_prompt()  # identical across tasks unless the code changed (keeps the prompt cache warm)
        if self.history[0].get("content") != system:
            self.history[0] = {"role": "system", "content": system}
        self._drop_images(keep=0)  # a new task starts without old screenshots (and can use text-only models)
        context = task_context(policy.current().describe(), _client_kind())
        self.history.append({"role": "user", "content": f"{text}\n\n{context}"})
        self._extras: dict = {}  # reply buttons / hand-over requested by meta tools this turn
        # approval scopes the user granted in this chat (this phone's session), e.g. "app:spotify": a follow-up
        # message in the same chat doesn't ask again for the same app
        self._grants = self._chat_grants(phone, sid)
        self._failures: dict[str, int] = {}  # identical failing calls this task (to stop retry loops)
        self._repeats: dict[str, int] = {}  # calls per tool's repeat_key this task (to stop click loops)
        self._acted = False  # any tool called this task
        empty = 0  # replies with neither text nor a tool call (Gemini's malformed function calls)
        self._nudged = False  # pushed once to act instead of only answering
        log.info("task started (%d chars)", len(text))
        final_text, model = "", ""
        try:
            for _ in range(self.settings.max_agent_steps):
                await self.send("agent.status", {"state": "thinking"}, sid)
                self._read_inbox()
                await self._fit_context()
                msg, model = await self._llm_turn(sid)
                self.history.append(msg)
                final_text = msg.get("content") or final_text
                calls = msg.get("tool_calls") or []
                log.info("model %s (%s): %s; text: %r", model or "?", self._finish or "?",
                         ", ".join(c["function"]["name"] for c in calls) or "no tool calls",
                         (msg.get("content") or "")[:160])
                if not calls and not (msg.get("content") or "").strip():
                    # Nothing came back (Gemini does this when it botches a tool call, e.g. with a whole program
                    # as an argument). Don't end the task in silence: ask again, then tell the user.
                    self.history.pop()
                    empty += 1
                    if empty <= 2:
                        log.warning("empty reply (%s); asking again", self._finish or "?")
                        self.history.append({"role": "user", "content": (
                            "[System] Your last reply came back empty, so nothing happened. Try again. If you meant "
                            "to call a tool, make one call with valid JSON arguments; for a long program, write it "
                            "with write_file first, then run that file.")})
                        continue
                    final_text = ("Sorry, the AI model gave an empty answer three times, so I couldn't do this. "
                                  "Please try again, maybe in smaller steps.")
                    break
                if not calls:
                    nudge = self._nudge(text, msg.get("content") or "")
                    if self._inbox or nudge:  # the user wrote meanwhile, or the answer skipped the work: go on
                        await self.send("chat.agent.done", {"text": final_text, "model": model, **self._extras}, sid)
                        final_text, self._extras = "", {}
                        if nudge:
                            log.info("nudged to act: %s", nudge[:60])
                            self.history.append({"role": "user", "content": nudge})
                        continue
                    break
                self._images = []
                for call in calls:
                    await self._handle_call(call, sid)
                self._attach_images()
            else:
                final_text += (f"\n\n(Paused after {self.settings.max_agent_steps} steps. "
                               "Reply \"continue\" to keep going.)")
            await self.send("chat.agent.done", {"text": final_text, "model": model, **self._extras}, sid)
        except asyncio.CancelledError:
            self._close_dangling_calls()
            await self.send("chat.agent.done", {"text": "Stopped.", "model": model}, sid)
        except Exception as e:
            log.exception("agent failed")
            self._close_dangling_calls()
            await self.send("error", {"code": "agent_error", "message": self._explain(e)}, sid)
        finally:
            await self.send("agent.status", {"state": "idle"}, sid)

    def _explain(self, e: Exception) -> str:
        """The error for the phone: with no cloud model set up, say how to add one instead of a connection error
        from the local Ollama fallback that a new computer doesn't have."""
        from .models import ADD_KEY_HINT, has_cloud_model

        try:
            no_model = not has_cloud_model(self.settings)
        except Exception:  # keychain unavailable: fall back to the raw error
            no_model = False
        if no_model:
            return f"No AI model is set up on this computer yet. {ADD_KEY_HINT} Gemini has a free key."
        return str(e)[:300]

    async def _llm_turn(self, sid: str | None) -> tuple[dict, str]:
        """Run one streamed completion; forward text deltas; assemble tool calls."""
        stream = await complete(self.router, self.history, self.tools.schemas())
        content, model = "", ""
        calls: dict[int, dict] = {}
        self._finish = ""
        chunks: list = []
        async for chunk in stream:
            chunks.append(chunk)
            model = getattr(chunk, "model", model) or model
            self._finish = getattr(chunk.choices[0], "finish_reason", None) or self._finish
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
        if thinking := _thinking_blocks(chunks):
            # Claude needs its thinking block back in front of its tool call on the next request (else 400)
            msg["thinking_blocks"] = thinking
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
        if tool.repeat_limit is not None:
            rkey = f"{name}:{tool.repeat_key(args)}"
            if self._repeats.get(rkey, 0) >= tool.repeat_limit:
                return self._tool_reply(call_id, (
                    f"Not done: you already did this {tool.repeat_limit} times in this task and it hasn't worked. "
                    "Stop repeating it. Tell the user what you see on screen and what you tried, and offer "
                    "hand_over or another way."))
            self._repeats[rkey] = self._repeats.get(rkey, 0) + 1
        self._acted = True
        if tool.bypasses_rules and not policy.current().unrestricted():
            audit({"tool": name, "args": args, "policy": "denied", "phone": policy.current_phone()})
            policy.note_denial(policy.current_phone(), name)
            await self.send("tool.result", {"call_id": call_id, "ok": False, "summary": "blocked by rules"}, sid)
            return self._tool_reply(call_id, (
                f"{name} is off for this phone: its permission rules (set on the computer) restrict folders, and "
                "this tool could get around them. Use the file tools within the allowed folders instead, or tell "
                "the user it's blocked by the rules. Don't try another way around them."))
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
                self._grants.add(scope)  # e.g. allow ui_*/AppleScript in Spotify for the rest of this chat
        if not approved:
            audit({"tool": name, "args": args, "risk": risk, "approved": False})
            await self.send("tool.result", {"call_id": call_id, "ok": False, "summary": "denied"}, sid)
            return self._tool_reply(call_id, (
                "The user said no to this action. Don't retry it in this request; offer another way or ask. "
                "It applies only to this one action: for later requests, use this tool again (they're asked "
                "each time), never tell them you can't."))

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
        if result.image:
            self._images.append(result.image)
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

    def _nudge(self, request: str, reply: str) -> str:
        """Once per task: a push to act when the answer only talked. Gemini Flash sometimes types a tool call
        out as text (so nothing runs), or pastes code the user asked it to run."""
        if self._nudged:
            return ""
        note = ""
        typed_call = TEXT_CALL.search(reply) or any(
            re.search(rf"\b{re.escape(n)}\s*\(\s*\w+\s*=", reply) for n in self.tools.names())
        if typed_call:
            note = ("[System] You wrote a tool call as text, so nothing ran. Make the tool call itself, "
                    "properly, instead of writing it out.")
        elif not self._acted and SOURCE_BLOCK.search(reply) and RUN_WORDS.search(request):
            note = ("[System] The user asked you to run code, but nothing ran in this request: you only wrote it "
                    "out. Run it now in the same place as before in this conversation (e.g. the online compiler "
                    "in the browser) or where the user said; only if there's neither, save it with write_file and "
                    "run it with run_shell. Then report the real output.")
        self._nudged = bool(note)
        return note

    def _read_inbox(self) -> None:
        if not self._inbox:
            return
        texts, self._inbox = self._inbox, []
        note = "\n".join(f"- {t}" for t in texts)
        self.history.append({"role": "user", "content": "[New message(s) from the user while you were working. "
                                                        "Take them into account from now on; they may change or "
                                                        f"correct the task.]\n{note}"})

    def _attach_images(self) -> None:
        """Screenshots go in a user message after all of this round's tool results: tool messages can't carry
        images on most providers, and nothing may come between a tool call and its results."""
        if not self._images:
            return
        from ..tools.vision import data_url

        parts: list[dict] = [{"type": "text", "text": "Screenshot of the screen now (positions 0-1000, x from left, "
                                                       "y from top):"}]
        for image in self._images[-1:]:  # one is enough; the latest shows the current screen
            parts.append({"type": "image_url", "image_url": {"url": data_url(image)}})
        self.history.append({"role": "user", "content": parts})
        if sum(isinstance(m.get("content"), list) for m in self.history) > MAX_IMAGES:
            self._drop_images(keep=KEEP_IMAGES)

    def _drop_images(self, keep: int) -> None:
        """Replace all but the newest `keep` screenshots with a note (they're large and soon out of date)."""
        seen = 0
        for i in range(len(self.history) - 1, -1, -1):
            m = self.history[i]
            if isinstance(m.get("content"), list):
                seen += 1
                if seen > keep:
                    self.history[i] = {"role": m["role"], "content": OLD_IMAGE}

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

    # ---- context management ----
    @staticmethod
    def _text(m: dict) -> str:
        c = m.get("content") or ""
        if isinstance(c, list):  # a screenshot message: its text parts only
            return " ".join(p.get("text", "") for p in c if p.get("type") == "text")
        return c

    @classmethod
    def _size(cls, messages: list[dict]) -> int:
        total = 0
        for m in messages:
            total += len(cls._text(m)) + len(json.dumps(m.get("tool_calls") or ""))
            if isinstance(m.get("content"), list):
                total += IMAGE_CHARS
        return total

    async def _fit_context(self) -> None:
        """Keep the history under the budget without losing the thread of a long task.

        First shorten old tool outputs (cheap); if that isn't enough, have the model summarize everything
        but the most recent messages. If summarizing fails, fall back to dropping old turns.
        """
        budget = self.settings.context_budget_chars
        if self._size(self.history) <= budget:
            return
        tool_idx = [i for i, m in enumerate(self.history) if m["role"] == "tool"]
        for i in tool_idx[:-KEEP_TOOL_OUTPUTS]:  # oldest first, until well under budget (room for many steps)
            if self._size(self.history) <= budget * TRIM_TO:
                break
            content = self.history[i]["content"] or ""
            if isinstance(content, str) and len(content) > OLD_OUTPUT_CHARS:
                short = content[:OLD_OUTPUT_CHARS] + "\n…[older output shortened]\n</tool_output>"
                self.history[i] = {**self.history[i], "content": short}
        if self._size(self.history) <= budget:
            return

        split = max(1, len(self.history) - KEEP_RECENT)
        while split > 1 and self.history[split]["role"] == "tool":  # never separate a tool call from its result
            split -= 1
        head, tail = self.history[1:split], self.history[split:]
        if len(head) < 2:
            return self._trim_history(keep=KEEP_RECENT)
        transcript = self._render(head)
        if len(transcript) > budget:  # keep the start (the original request) and the most recent work
            transcript = transcript[:budget // 4] + "\n…\n" + transcript[-(budget * 3 // 4):]
        try:
            summary = await summarize(self.router, transcript)
        except Exception:
            log.warning("history summary failed; dropping old turns instead", exc_info=True)
            summary = ""
        if not summary:
            return self._trim_history(keep=KEEP_RECENT)
        self.history = [self.history[0], {"role": "user", "content": f"{SUMMARY_TAG}\n{summary}"}, *tail]

    @classmethod
    def _render(cls, messages: list[dict]) -> str:
        lines = []
        for m in messages:
            content = cls._text(m)[:1500]
            if m["role"] == "tool":
                lines.append(f"TOOL RESULT: {content}")
                continue
            if content:
                lines.append(f"{m['role'].upper()}: {content}")
            for c in m.get("tool_calls") or []:
                lines.append(f"CALL {c['function']['name']}({c['function']['arguments'][:500]})")
        return "\n".join(lines)

    def _trim_history(self, keep: int = 40) -> None:
        """Keep the system prompt + recent turns, never splitting a tool call from its result."""
        if len(self.history) <= keep:
            return
        tail = self.history[-keep:]
        while tail and tail[0]["role"] == "tool":
            tail.pop(0)
        self.history = [self.history[0], *tail]


def _client_kind() -> str:
    """Whether the current request came from a phone or a browser (both are paired clients, see e2ee.Phone)."""
    from .. import e2ee

    pid = policy.current_phone()
    try:
        ph = e2ee.load_phones().get(pid or "")
    except Exception:  # the keychain may be unavailable (tests, headless): it's only wording
        return "phone"
    return ph.kind if ph else "phone"
