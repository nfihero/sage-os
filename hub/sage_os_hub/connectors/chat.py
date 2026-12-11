"""Chat with any OpenAI-compatible model (DECISIONS D22.2): Sage OS's own local engine, ChatGPT (OpenAI),
Gemini (Google's OpenAI-compatible endpoint), Ollama, LM Studio. One connector, many providers.

The model gets the Bookshelf tools as function calls (read freely, write only by proposing, I1). Sage OS
runs the tool loop itself, so the model can't do anything those tools don't allow: no shell, no files.
Transcripts live in hub.db like Claude's.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

from ..knowledge.tools import (INSTRUCTIONS, LIST_DESC, PROPOSE_DESC, READ_DESC, READ_SOURCE_DESC, SEARCH_DESC,
                               SEARCH_SOURCES_DESC, as_text)
from .base import AgentBusy, AgentConnector, AgentError, InvalidRequest, SessionNotFound
from ..sync import new_id

log = logging.getLogger("sage_os")
MAX_ROUNDS = 8            # tool calls per message before Sage OS stops the loop
HISTORY = 40              # past messages sent with each turn

SYSTEM = f"""You are an assistant inside Sage OS, the user's personal knowledge hub. The user's notes (the
Bookshelf) and their documents (the source library) are reachable through your tools; messages may also
carry excerpts Sage OS picked for them. {INSTRUCTIONS}
Answer from the user's own material when it is relevant and say which note or document you used. If the
material doesn't cover something, say so rather than guessing."""


def _fn(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc,
                                             "parameters": {"type": "object", "properties": props, "required": list(required)}}}


TOOLS = [
    _fn("search_notes", SEARCH_DESC, {"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"]),
    _fn("read_note", READ_DESC, {"uid": {"type": "string"}}, ["uid"]),
    _fn("search_sources", SEARCH_SOURCES_DESC, {"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"]),
    _fn("read_source", READ_SOURCE_DESC, {"source": {"type": "string"}, "path": {"type": "string"},
                                          "offset": {"type": "integer"}}, ["source", "path"]),
    _fn("propose_note", PROPOSE_DESC, {"changes": {"type": "array", "items": {"type": "object"}},
                                       "summary": {"type": "string"}}, ["changes"]),
    _fn("list_proposals", LIST_DESC, {"status": {"type": "string", "enum": ["pending", "applied", "rejected"]}}),
]


class ChatConnector(AgentConnector):
    id, label, kind, vendor = "chat", "Chat", "local", "openai-compatible"
    capabilities = frozenset({"chat", "interrupt", "history", "model_pick"})

    def __init__(self, hub):
        self.hub = hub
        self.tasks: dict[str, asyncio.Task] = {}

    def info(self) -> dict:
        return super().info() | {"providers": [p.info() for p in self.hub.providers.values()]}

    def pane(self, session_id: str) -> str:
        return f"chat:{session_id}"

    # -- sessions ------------------------------------------------------------------------------------
    def sessions(self) -> list[dict]:
        return [s | {"status": "running" if self.busy(s["id"]) else "idle"} for s in self.hub.store.chat_sessions()]

    def publish(self):
        self.hub.panel("chat", {"sessions": self.sessions()})

    def _get(self, sid: str) -> dict:
        s = self.hub.store.chat_session(sid)
        if not s:
            raise SessionNotFound(sid)
        return s

    async def create_session(self, title: str | None = None, **options) -> dict:
        provider, model = options.get("provider"), options.get("model")
        if provider not in self.hub.providers:
            raise InvalidRequest(f"no model provider {provider!r}; connect one first")
        if not model:
            raise InvalidRequest("pick a model")
        now = time.time()
        row = {"id": new_id("ch_"), "title": title or "New chat", "provider": provider,
               "model": str(model)[:200], "created": now, "updated": now}
        self.hub.store.upsert_chat_session(row)
        self.publish()
        return row

    def busy(self, session_id: str) -> bool:
        t = self.tasks.get(session_id)
        return bool(t and not t.done())

    async def history(self, session_id: str) -> list[dict]:
        self._get(session_id)
        return self.hub.store.chat_items(session_id)

    # -- a turn ----------------------------------------------------------------------------------------
    def _item(self, sid, kind, data):
        it = self.hub.store.add_chat_item(sid, kind, data)
        self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "item", "item": it})

    async def send(self, session_id: str, text: str, shown: str | None = None) -> None:
        s = self._get(session_id)
        if self.busy(session_id):
            raise AgentBusy("still answering the previous message")
        stand_in = None
        if s["provider"] == "engine":                 # game mode (G1): the main model may be unloaded
            gm, e = getattr(self.hub, "gamemode", None), self.hub.engine
            if gm and gm.paused:
                if not (e and e.serving):
                    raise InvalidRequest(f"The local model is {gm.reason()}. Pick a cloud model for now, or let a "
                                         "small model keep working (the inbox asks).")
                stand_in = e.serving["id"]
        past = [i for i in self.hub.store.chat_items(session_id) if i["kind"] in ("user", "text")][-HISTORY:]
        if s["title"] == "New chat":
            s["title"] = (shown or text).strip().splitlines()[0][:60] or "New chat"
        s["updated"] = time.time()
        self.hub.store.upsert_chat_session(s)
        self._item(session_id, "user", {"text": shown if shown is not None else text})
        if stand_in:
            self._item(session_id, "note", {"text": f"Answered by {stand_in}: game mode unloaded the main model."})
        ctx = self.hub.threads.context_for("chat", session_id) if hasattr(self.hub, "threads") else None
        msgs = [{"role": "system", "content": SYSTEM + (f"\n\nThe user started this conversation with another AI. "
                                                        f"Carry on from it. The conversation so far:\n\n{ctx}" if ctx else "")}]
        msgs += [{"role": "user" if i["kind"] == "user" else "assistant", "content": i["data"].get("text", "")} for i in past]
        msgs.append({"role": "user", "content": text})
        self.tasks[session_id] = asyncio.create_task(self._run(s, msgs))
        self.publish()

    async def interrupt(self, session_id: str) -> None:
        t = self.tasks.get(session_id)
        if t and not t.done():
            t.cancel()

    async def _ensure_engine_ready(self, sid: str, model_id: str) -> None:
        """If this chat targets the local engine, start the model if needed and wait until llama-server is ready."""
        e = getattr(self.hub, "engine", None)
        if not e or not e.binary():
            return
        gm = getattr(self.hub, "gamemode", None)
        paused = bool(gm and gm.paused)
        if not e.serving or (not paused and e.serving.get("id") != model_id):
            self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "thinking_delta",
                              "text": f"Starting local model {model_id}...\n"})
            await asyncio.to_thread(e.start, model_id)
            self.hub.panel("engine", e.status())
        if e.serving and not e.serving.get("ready"):
            self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "thinking_delta",
                              "text": "Loading model into memory...\n"})
            deadline = time.time() + 120
            while time.time() < deadline:
                ready = await asyncio.to_thread(e.check_ready)
                if ready:
                    self.hub.panel("engine", e.status())
                    return
                await asyncio.sleep(0.5)
            raise AgentError("Local model took too long to finish loading. Check MODELS or Engine Logs.")

    async def _run(self, s: dict, msgs: list[dict]):
        sid, started = s["id"], time.time()
        provider = self.hub.providers.get(s["provider"])
        tools = TOOLS
        spent = {"in": 0, "out": 0, "estimated": False}                 # this turn's tokens, over every round (D40)
        try:
            if provider is None:
                raise AgentError(f"model provider {s['provider']!r} is no longer configured")
            if s["provider"] == "engine":
                await self._ensure_engine_ready(sid, s["model"])
            for _ in range(MAX_ROUNDS):
                spent["thought"] = ""
                try:
                    text, calls = await self._complete(provider, s["model"], msgs, tools, spent)
                except _ToolsUnsupported:
                    tools = None                     # some models/servers can't do function calls: answer without
                    spent["thought"] = ""
                    text, calls = await self._complete(provider, s["model"], msgs, None, spent)
                thought = (spent.get("thought") or "").strip()
                if thought:
                    self._item(sid, "thinking", {"text": thought[:16000]})
                if text.strip():
                    self._item(sid, "text", {"text": text})
                if not calls:
                    if spent.get("finish") == "length" or not text.strip():
                        why = ("it stopped while still thinking" if spent.get("thought_only")
                               else "it hit the model's length limit" if spent.get("finish") == "length" else "it came back empty")
                        self._item(sid, "error", {"text": f"The reply was cut off ({why}). Try again, or pick another model "
                                                           "in the AI picker above the chat."})
                    break
                msgs.append({"role": "assistant", "content": text or None, "tool_calls": calls})
                for c in calls:
                    name, raw = c["function"]["name"], c["function"].get("arguments") or "{}"
                    try:
                        args = json.loads(raw) if raw.strip() else {}
                    except ValueError:
                        args = {}
                    self._item(sid, "tool_use", {"id": c["id"], "tool": name, "summary": raw[:160], "input": args})
                    result = await self._tool(sid, name, args)
                    self._item(sid, "tool_result", {"id": c["id"], "tool": name, "text": result[:6000]})
                    msgs.append({"role": "tool", "tool_call_id": c["id"], "content": result})
            else:
                self._item(sid, "note", {"text": f"Stopped after {MAX_ROUNDS} rounds of tool calls."})
        except asyncio.CancelledError:
            self._item(sid, "note", {"text": "Stopped."})
        except Exception as exc:                     # noqa: BLE001 -- shown in the pane
            log.warning("chat %s failed: %s", sid, exc)
            self._item(sid, "error", {"text": str(exc)})
        finally:
            if spent["in"] or spent["out"]:
                try:
                    self.hub.usage.record("chat", s["provider"], s["model"], self.pane(sid), spent["in"], spent["out"], spent["estimated"])
                except Exception as exc:              # noqa: BLE001 -- bookkeeping never breaks a chat
                    log.warning("usage: %s", exc)
            self._item(sid, "note", {"text": "turn complete", "turn_end": True, "ms": int((time.time() - started) * 1000),
                                     "in": spent["in"], "out": spent["out"]})
            self.tasks.pop(sid, None)
            self.publish()

    async def _complete(self, provider, model: str, msgs: list[dict], tools, spent: dict | None = None) -> tuple[str, list[dict]]:
        """One streamed completion. -> (assistant text, tool calls). Text deltas stream to the pane; thinking
        (reasoning_content or <think> blocks) streams as thinking_delta for the IDE terminal; the tokens the
        provider reports (or an estimate) are added to `spent`."""
        key = provider.key()
        body = {"model": model, "messages": msgs, "stream": True}
        if provider.id not in NO_USAGE:
            body["stream_options"] = {"include_usage": True}
        if tools:
            body["tools"] = tools
        text, calls, reported, finish = "", {}, None, None
        reasoning = ""
        think = ThinkFilter()
        sid = next((k for k, t in self.tasks.items() if t is asyncio.current_task()), None)
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=600)) as c:
            async with c.stream("POST", f"{provider.base_url.rstrip('/')}/chat/completions", json=body,
                                headers={"Authorization": f"Bearer {key}"} if key else {}) as r:
                if self.hub and hasattr(self.hub, "usage"):
                    self.hub.usage.note_limits(provider.id, r.headers)
                if r.status_code >= 400:
                    detail = (await r.aread()).decode("utf-8", "replace")[:400]
                    if "stream_options" in body and r.status_code in (400, 422) and "stream_options" in detail.lower():
                        NO_USAGE.add(provider.id)            # an older server that refuses the usage option: ask without it
                        return await self._complete(provider, model, msgs, tools, spent)
                    if tools and r.status_code in (400, 422, 500) and "tool" in detail.lower():
                        raise _ToolsUnsupported()
                    raise AgentError(f"{provider.label}: HTTP {r.status_code}: {detail}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("usage"):
                        reported = chunk["usage"]
                    for ch in chunk.get("choices") or []:
                        finish = ch.get("finish_reason") or finish
                        d = ch.get("delta") or {}
                        r_delta = d.get("reasoning_content") or d.get("reasoning")
                        if r_delta:
                            reasoning += r_delta
                            if sid:
                                self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "thinking_delta", "text": r_delta})
                        if d.get("content"):                 # thinking (<thought>/<think> blocks) goes to the terminal, not the reply
                            prev_t = len(think.thought)
                            shown = think.feed(d["content"])
                            t_delta = think.thought[prev_t:]
                            if t_delta and sid:
                                self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "thinking_delta", "text": t_delta})
                            text += shown
                            if sid and shown:
                                self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "delta", "text": shown})
                        for tc in d.get("tool_calls") or []:
                            # OpenAI streams pieces keyed by index; some servers (Gemini) send whole calls without one
                            idx = tc["index"] if "index" in tc else (len(calls) if tc.get("id") or not calls else len(calls) - 1)
                            slot = calls.setdefault(idx, {"id": tc.get("id") or f"call_{idx}",
                                                          "type": "function", "function": {"name": "", "arguments": ""}})
                            fn = tc.get("function") or {}
                            slot["function"]["name"] += fn.get("name") or ""
                            slot["function"]["arguments"] += fn.get("arguments") or ""
        prev_t = len(think.thought)
        tail = think.flush()
        t_tail = think.thought[prev_t:]
        if t_tail and sid:
            self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "thinking_delta", "text": t_tail})
        if tail:
            text += tail
            if sid:
                self.hub.publish({"t": "chat", "pane": self.pane(sid), "op": "delta", "text": tail})
        total_thought = (reasoning + ("\n" if reasoning and think.thought else "") + think.thought).strip()
        if spent is not None:
            spent["thought"] = total_thought
            spent["finish"], spent["thought_only"] = finish, bool(total_thought) and not text.strip()
            if reported and (reported.get("prompt_tokens") or reported.get("completion_tokens")):
                spent["in"] += int(reported.get("prompt_tokens") or 0)
                spent["out"] += int(reported.get("completion_tokens") or 0)
            else:                                    # the provider didn't say: estimate from the text (D40)
                spent["in"] += sum(len(str(m.get("content") or "")) for m in msgs) // 4
                spent["out"] += (len(text) + len(total_thought) + sum(len(c["function"]["arguments"]) for c in calls.values())) // 4
                spent["estimated"] = True
        return text, [calls[i] for i in sorted(calls)]

    async def _tool(self, sid: str, name: str, a: dict) -> str:
        t, agent = self.hub.bookshelf_tools, self.pane(sid)    # the agent id is the chat: Sage OS sets it, not the model
        try:
            if name == "search_notes":
                r = await t.search(agent, str(a.get("query", "")), int(a.get("limit") or 10))
            elif name == "read_note":
                r = await t.read(agent, str(a.get("uid", "")))
            elif name == "search_sources":
                r = await t.search_sources(agent, str(a.get("query", "")), int(a.get("limit") or 10))
            elif name == "read_source":
                r = await t.read_source(agent, str(a.get("source", "")), str(a.get("path", "")), int(a.get("offset") or 0))
            elif name == "propose_note":
                ch = a.get("changes")
                if not isinstance(ch, list) or not ch:
                    r = {"error": "changes must be a non-empty list"}
                else:
                    r = await t.propose(agent, ch[:50], str(a.get("summary", ""))[:500])
            elif name == "list_proposals":
                r = await t.proposals(agent, a.get("status"))
            else:
                r = {"error": f"no tool {name!r}"}
        except (TypeError, ValueError) as exc:
            r = {"error": f"bad arguments: {exc}"}
        return as_text(r)


class ThinkFilter:
    """Hides a model's thinking that arrives inside the reply (<thought>, <think>, <thinking> blocks; Mac test, D42),
    across streamed pieces that may split a tag. What's inside is kept apart in `thought`."""
    TAGS = ("thought", "thinking", "think")

    def __init__(self):
        self.buf, self.inside, self.thought = "", None, ""

    def feed(self, piece: str) -> str:
        self.buf += piece
        out = ""
        while self.buf:
            low = self.buf.lower()
            if self.inside:
                close = f"</{self.inside}>"
                i = low.find(close)
                if i < 0:                                  # keep enough to recognise a close tag split in two
                    keep = len(close) - 1
                    self.thought += self.buf[:-keep] if len(self.buf) > keep else ""
                    self.buf = self.buf[-keep:] if len(self.buf) > keep else self.buf
                    break
                self.thought += self.buf[:i]
                self.buf, self.inside = self.buf[i + len(close):], None
                continue
            i = low.find("<")
            if i < 0:
                out, self.buf = out + self.buf, ""
                break
            out, self.buf, low = out + self.buf[:i], self.buf[i:], low[i:]
            tag = next((t for t in self.TAGS if low.startswith(f"<{t}>")), None)
            if tag:
                self.buf, self.inside = self.buf[len(tag) + 2:], tag
                continue
            if any(f"<{t}>".startswith(low) for t in self.TAGS):
                break                                      # maybe the start of a tag: wait for more
            out, self.buf = out + "<", self.buf[1:]
        return out

    def flush(self) -> str:
        rest, self.buf = self.buf, ""
        if self.inside:
            self.thought += rest
            return ""
        return rest


NO_USAGE: set[str] = set()      # providers that refused stream_options this run (their tokens are estimated)


class _ToolsUnsupported(Exception):
    pass
