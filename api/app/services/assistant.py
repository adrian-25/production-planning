"""The assistant as a service. One long-lived task per chat session owns its Claude client (the SDK's task scopes must not cross requests).

Events streamed to the browser: text, tool, approval_requested, approval_decided, done, error.
The person chatting only REQUESTS gated actions; a different approver decides in the app (see services/approvals.py)."""
import asyncio
import dataclasses
import json
import time
import uuid
from collections.abc import AsyncIterator, Callable

from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, ResultMessage, TextBlock, ToolUseBlock

from moz_planner import config, ui_nav
from moz_planner.agent import chat
from moz_planner.agent.session import Session as AgentSession

from ..core.settings import get_settings
from ..db import session_factory
from . import approvals, jobs

PREFIX = chat.PREFIX
MAX_SESSIONS_PER_USER = 3
IDLE_CLOSE_S = 3600
START_TIMEOUT_S = 180


class AssistantError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclasses.dataclass
class Handle:
    id: str
    user: str
    session: AgentSession
    inbox: asyncio.Queue
    ready: asyncio.Event
    loop: asyncio.AbstractEventLoop
    task: asyncio.Task | None = None
    out: asyncio.Queue | None = None
    busy: bool = False
    failed: str | None = None
    last_used: float = dataclasses.field(default_factory=time.monotonic)


def _short(d, n: int = 200) -> str:
    s = json.dumps(d, default=str, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "..."


def events_from(msg) -> list[dict]:
    ev: list[dict] = []
    if isinstance(msg, AssistantMessage):
        for b in msg.content:
            if isinstance(b, TextBlock) and b.text.strip():
                ev.append({"type": "text", "text": b.text})
            elif isinstance(b, ToolUseBlock):
                ev.append({"type": "tool", "name": b.name.replace(PREFIX, ""), "input": _short(b.input)})
    elif isinstance(msg, ResultMessage):
        u = msg.usage or {}
        ev.append({"type": "done", "turns": msg.num_turns, "cost_usd": msg.total_cost_usd, "is_error": bool(msg.is_error),
                   "error": (msg.errors or None), "output_tokens": u.get("output_tokens")})
    return ev


class AssistantManager:
    def __init__(self, client_factory: Callable = ClaudeSDKClient):
        self.client_factory = client_factory
        self.handles: dict[str, Handle] = {}

    # ---- lifecycle ----
    async def create(self, user: str, current_input: str) -> str:
        await self._sweep()
        if sum(1 for h in self.handles.values() if h.user == user) >= MAX_SESSIONS_PER_USER:
            raise AssistantError("too many open assistant sessions; close one first", 429)
        loop = asyncio.get_running_loop()
        sid = uuid.uuid4().hex[:16]
        h = Handle(id=sid, user=user, session=None, inbox=asyncio.Queue(), ready=asyncio.Event(), loop=loop)    # type: ignore[arg-type]
        h.session = AgentSession(user=user, current_input=current_input, approval_mode="web",
                                 ask_human=lambda text, tool, args: self._ask_approver(h, text, tool, args),
                                 enqueue_run=lambda params, approver: self._enqueue(h, params, approver),
                                 on_notice=lambda text: self._emit(h, {"type": "text", "text": text, "source": "app"}),
                                 on_ui=lambda ev: self._emit(h, ev))
        s = get_settings()
        options = chat.make_options(h.session, s.assistant_model, env=chat.SUBSCRIPTION_ENV if s.assistant_use_login else None)
        h.task = asyncio.create_task(self._actor(h, options))
        self.handles[sid] = h
        try:
            await asyncio.wait_for(h.ready.wait(), START_TIMEOUT_S)
        except TimeoutError:
            await self.close(sid)
            raise AssistantError("the assistant did not start in time", 504) from None
        if h.failed:
            await self.close(sid)
            raise AssistantError(f"the assistant could not start: {h.failed}", 502)
        return sid

    async def close(self, sid: str) -> None:
        h = self.handles.pop(sid, None)
        if not h or not h.task:
            return
        h.inbox.put_nowait(None)
        try:
            await asyncio.wait_for(h.task, 15)
        except (TimeoutError, Exception):         # noqa: BLE001 - closing: whatever went wrong, the task is cancelled below
            h.task.cancel()

    async def close_all(self) -> None:
        for sid in list(self.handles):
            await self.close(sid)

    async def _sweep(self) -> None:
        now = time.monotonic()
        for sid, h in list(self.handles.items()):
            if not h.busy and now - h.last_used > IDLE_CLOSE_S:
                await self.close(sid)

    def get(self, sid: str, user: str) -> Handle:
        h = self.handles.get(sid)
        if not h or h.user != user:                      # another user's session looks the same as a missing one
            raise AssistantError("unknown assistant session", 404)
        return h

    # ---- chat ----
    async def send(self, sid: str, user: str, text: str, page: dict | None = None) -> AsyncIterator[dict]:
        h = self.get(sid, user)
        if h.busy:
            raise AssistantError("the assistant is still answering the previous message", 409)
        out: asyncio.Queue = asyncio.Queue()
        h.busy = True
        clean = ui_nav.clean_page(page)
        h.session.page = clean                              # validated: known screen, short string params
        h.session.begin_run()
        line = ui_nav.describe_page(clean)
        prompt = f"{line}\n\n{text}" if line else text
        h.inbox.put_nowait((prompt, out))
        try:
            while True:
                ev = await out.get()
                if ev is None:
                    break
                yield ev
        finally:
            h.busy, h.last_used = False, time.monotonic()

    async def _actor(self, h: Handle, options) -> None:
        try:
            async with self.client_factory(options) as client:
                h.ready.set()
                while True:
                    item = await h.inbox.get()
                    if item is None:
                        break
                    text, out = item
                    h.out = out
                    try:
                        await client.query(text)
                        async for msg in client.receive_response():
                            for ev in events_from(msg):
                                if ev["type"] == "text":
                                    h.session.note_text(ev["text"])
                                await out.put(ev)
                        banner = h.session.finish_turn()
                        if banner:
                            await out.put({"type": "text", "text": banner, "source": "app"})
                    except Exception as e:               # noqa: BLE001 - reported to the user, never swallowed
                        await out.put({"type": "error", "message": f"{type(e).__name__}: {e}"})
                    await out.put(None)
        except Exception as e:               # noqa: BLE001 - recorded in h.failed and shown to the user
            h.failed = f"{type(e).__name__}: {e}"
            h.ready.set()
            if h.out is not None:
                await h.out.put({"type": "error", "message": h.failed})
                await h.out.put(None)

    # ---- called from the tool thread ----
    def _emit(self, h: Handle, ev: dict) -> None:
        if h.out is not None:
            h.loop.call_soon_threadsafe(h.out.put_nowait, ev)

    def _ask_approver(self, h: Handle, text: str, tool: str, args: dict) -> tuple[bool, str, str]:
        factory = session_factory()
        with factory() as db:
            req = approvals.create_request(db, tool, args, text, "assistant", h.user)
        self._emit(h, {"type": "approval_requested", "id": req.id, "kind": tool, "description": text, "requested_by": h.user, "needs_ack": approvals.non_yellow_count(req) > 0})
        ok, approver, reason = approvals.wait_for_decision(factory, req.id, float(config.policy()["approval_timeout_s"]), get_settings().approval_poll_s)
        self._emit(h, {"type": "approval_decided", "id": req.id, "approved": ok, "by": approver, "reason": reason})
        return ok, approver, reason

    def _enqueue(self, h: Handle, params: dict, approver: str) -> dict:
        with session_factory()() as db:
            job = jobs.enqueue(db, params, requested_by=h.user, approved_by=approver)
            return {"queued": True, "job_id": job.id, "note": "A full run takes about 6 to 7 minutes (both plans). It runs in the background; follow its stage and elapsed time on the Runs screen. "
                                                              "Ask me to compare it once it shows as done."}


_manager: AssistantManager | None = None


def get_manager() -> AssistantManager:
    global _manager
    if _manager is None:
        _manager = AssistantManager()
    return _manager


def set_manager(m: AssistantManager | None) -> None:
    global _manager
    _manager = m
