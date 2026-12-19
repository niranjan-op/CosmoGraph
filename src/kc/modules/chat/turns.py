"""Detached server-side chat turn registry so SSE disconnects (page refresh) never kill generation,
while explicit Stop requests cleanly cancel the running task and persist `status='cancelled'`."""
from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

_FINISHED_TTL_SECONDS = 900.0  # Keep finished turn buffers 15 min for late reconnects
_MAX_FINISHED_TURNS = 64  # Bound retained finished turn payloads in process RAM


def _prune_finished_handles(turns: dict[str, Any], *, now: float) -> None:
    expired = [
        tid
        for tid, handle in turns.items()
        if handle.finished_at is not None and (now - handle.finished_at) > _FINISHED_TTL_SECONDS
    ]
    for tid in expired:
        turns.pop(tid, None)
    finished = [
        (handle.finished_at, tid)
        for tid, handle in turns.items()
        if handle.finished_at is not None
    ]
    if len(finished) > _MAX_FINISHED_TURNS:
        finished.sort()
        for _, tid in finished[: len(finished) - _MAX_FINISHED_TURNS]:
            turns.pop(tid, None)


class BackgroundTaskTracker:
    """Tracks detached best-effort post-turn background tasks (titles, compaction, curation) for clean shutdown."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    def spawn(self, coro: Any, *, name: str | None = None) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def shutdown(self) -> None:
        tasks = [t for t in list(self._tasks) if not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()


post_turn_tasks = BackgroundTaskTracker()


@dataclass
class ChatTurnHandle:
    turn_id: str
    project_uuid: str
    convo_uuid: str
    user_uuid: str
    human_message_uuid: str | None = None
    status: Literal["running", "done", "error", "cancelled"] = "running"
    trace_steps: list[dict[str, Any]] = field(default_factory=list)
    streaming_text: str = ""
    final_payload: dict[str, Any] | None = None
    error_payload: dict[str, Any] | None = None
    cancel_message: str | None = None
    subscribers: set[asyncio.Queue[tuple[str, Any]]] = field(default_factory=set)
    task: asyncio.Task[None] | None = None
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None


class ChatTurnManager:
    """Tracks in-flight and recently-finished streaming chat turns across client reconnects."""

    def __init__(self) -> None:
        self._turns: dict[str, ChatTurnHandle] = {}

    def cleanup_expired(self) -> None:
        _prune_finished_handles(self._turns, now=time.monotonic())

    def register(
        self,
        *,
        turn_id: str,
        project_uuid: str,
        convo_uuid: str,
        user_uuid: str,
        human_message_uuid: str | None = None,
    ) -> ChatTurnHandle:
        self.cleanup_expired()
        handle = ChatTurnHandle(
            turn_id=str(turn_id),
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user_uuid),
            human_message_uuid=str(human_message_uuid) if human_message_uuid else None,
        )
        self._turns[handle.turn_id] = handle
        return handle

    def get(self, turn_id: str) -> ChatTurnHandle | None:
        self.cleanup_expired()
        return self._turns.get(str(turn_id))

    def get_active_for_conversation(self, convo_uuid: str) -> ChatTurnHandle | None:
        self.cleanup_expired()
        cid = str(convo_uuid)
        for handle in reversed(list(self._turns.values())):
            if handle.convo_uuid == cid and handle.status == "running":
                return handle
        return None

    def _broadcast(self, handle: ChatTurnHandle, event_kind: str, payload: Any) -> None:
        for q in list(handle.subscribers):
            q.put_nowait((event_kind, payload))

    def publish_trace(self, turn_id: str, step: dict[str, Any]) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        step_copy = dict(step)
        step_id = str(step_copy.get("id") or "")
        replaced = False
        if step_id:
            for idx, existing in enumerate(handle.trace_steps):
                if str(existing.get("id") or "") == step_id:
                    handle.trace_steps[idx] = step_copy
                    replaced = True
                    break
        if not replaced:
            handle.trace_steps.append(step_copy)
        self._broadcast(handle, "trace", step_copy)

    def publish_token(self, turn_id: str, delta: str) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running" or not delta:
            return
        handle.streaming_text += delta
        self._broadcast(handle, "token", {"delta": delta})

    def reset_tokens(self, turn_id: str) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        if handle.streaming_text:
            handle.streaming_text = ""
            self._broadcast(handle, "token_reset", {})

    def finish_done(self, turn_id: str, payload: dict[str, Any]) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        handle.status = "done"
        handle.final_payload = payload
        handle.finished_at = time.monotonic()
        self._broadcast(handle, "done", payload)

    def finish_error(self, turn_id: str, error_payload: dict[str, Any]) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        handle.status = "error"
        handle.error_payload = error_payload
        handle.finished_at = time.monotonic()
        self._broadcast(handle, "error", error_payload)

    def finish_cancelled(self, turn_id: str, message: str = "Response stopped by user.") -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None:
            return
        if handle.status in ("done", "error"):
            return
        already = handle.status == "cancelled"
        handle.status = "cancelled"
        handle.cancel_message = message
        handle.finished_at = handle.finished_at or time.monotonic()
        if not already:
            self._broadcast(
                handle,
                "cancelled",
                {
                    "message_uuid": handle.turn_id,
                    "human_message_uuid": handle.human_message_uuid,
                    "convo_uuid": handle.convo_uuid,
                    "message": message,
                    "trace_steps": list(handle.trace_steps),
                },
            )

    def cancel(
        self,
        turn_id: str,
        *,
        project_uuid: str,
        convo_uuid: str,
        user_uuid: str | None = None,
    ) -> ChatTurnHandle | None:
        handle = self._turns.get(str(turn_id))
        if handle is None:
            return None
        if handle.project_uuid != str(project_uuid) or handle.convo_uuid != str(convo_uuid):
            return None
        if handle.status == "running":
            self.finish_cancelled(handle.turn_id)
            if handle.task is not None and not handle.task.done():
                handle.task.cancel()
        return handle

    async def stream_events(
        self,
        handle: ChatTurnHandle,
        *,
        keepalive_seconds: float = 8.0,
    ) -> AsyncIterator[tuple[str, Any]]:
        """Yield `(event_name, payload)` tuples for a client SSE connection.
        Disconnecting the client simply unsubscribes and NEVER cancels `handle.task`."""
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        handle.subscribers.add(queue)
        try:
            yield (
                "init",
                {
                    "message_uuid": handle.turn_id,
                    "human_message_uuid": handle.human_message_uuid,
                    "convo_uuid": handle.convo_uuid,
                    "status": handle.status,
                },
            )
            for step in list(handle.trace_steps):
                yield ("trace", step)
            if handle.streaming_text and handle.status == "running":
                yield ("token", {"delta": handle.streaming_text})

            if handle.status == "done" and handle.final_payload is not None:
                yield ("done", handle.final_payload)
                return
            if handle.status == "error" and handle.error_payload is not None:
                yield ("error", handle.error_payload)
                return
            if handle.status == "cancelled":
                yield (
                    "cancelled",
                    {
                        "message_uuid": handle.turn_id,
                        "human_message_uuid": handle.human_message_uuid,
                        "convo_uuid": handle.convo_uuid,
                        "message": handle.cancel_message or "Response stopped by user.",
                        "trace_steps": list(handle.trace_steps),
                    },
                )
                return

            while True:
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                except TimeoutError:
                    if handle.status == "done" and handle.final_payload is not None:
                        yield ("done", handle.final_payload)
                        return
                    if handle.status == "error" and handle.error_payload is not None:
                        yield ("error", handle.error_payload)
                        return
                    if handle.status == "cancelled":
                        yield (
                            "cancelled",
                            {
                                "message_uuid": handle.turn_id,
                                "human_message_uuid": handle.human_message_uuid,
                                "convo_uuid": handle.convo_uuid,
                                "message": handle.cancel_message or "Response stopped by user.",
                                "trace_steps": list(handle.trace_steps),
                            },
                        )
                        return
                    yield ("keepalive", None)
                    continue
                yield (kind, payload)
                if kind in ("done", "error", "cancelled"):
                    return
        finally:
            handle.subscribers.discard(queue)

    async def shutdown(self) -> None:
        for handle in list(self._turns.values()):
            if handle.task is not None and not handle.task.done():
                handle.task.cancel()
        tasks = [h.task for h in self._turns.values() if h.task is not None and not h.task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


chat_turn_manager = ChatTurnManager()


@dataclass
class CanvasTurnHandle:
    turn_id: str
    project_uuid: str
    user_uuid: str
    session_uuid: str | None = None
    status: Literal["running", "done", "error", "cancelled"] = "running"
    init_payload: dict[str, Any] | None = None
    trace_steps: list[dict[str, Any]] = field(default_factory=list)
    buffered_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    streaming_text: str = ""
    final_payload: dict[str, Any] | None = None
    error_payload: dict[str, Any] | None = None
    cancel_message: str | None = None
    subscribers: set[asyncio.Queue[tuple[str, Any]]] = field(default_factory=set)
    task: asyncio.Task[None] | None = None
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None


class CanvasTurnManager:
    """Detached server-side registry for Discovery Canvas turns so refreshes resume cleanly
    and SSE keepalives prevent proxy/Cloud Run idle disconnects."""

    def __init__(self) -> None:
        self._turns: dict[str, CanvasTurnHandle] = {}

    def cleanup_expired(self) -> None:
        _prune_finished_handles(self._turns, now=time.monotonic())

    def register(
        self,
        *,
        turn_id: str,
        project_uuid: str,
        user_uuid: str,
        session_uuid: str | None = None,
    ) -> CanvasTurnHandle:
        self.cleanup_expired()
        handle = CanvasTurnHandle(
            turn_id=str(turn_id),
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            session_uuid=str(session_uuid) if session_uuid else None,
        )
        self._turns[handle.turn_id] = handle
        return handle

    def get(self, turn_id: str) -> CanvasTurnHandle | None:
        self.cleanup_expired()
        return self._turns.get(str(turn_id))

    def get_active_for_session(self, session_uuid: str) -> CanvasTurnHandle | None:
        self.cleanup_expired()
        sid = str(session_uuid)
        for handle in reversed(list(self._turns.values())):
            if handle.session_uuid == sid and handle.status == "running":
                return handle
        return None

    def get_active_for_project(self, project_uuid: str) -> CanvasTurnHandle | None:
        self.cleanup_expired()
        pid = str(project_uuid)
        for handle in reversed(list(self._turns.values())):
            if handle.project_uuid == pid and handle.status == "running":
                return handle
        return None

    def _broadcast(self, handle: CanvasTurnHandle, event_kind: str, payload: Any) -> None:
        for q in list(handle.subscribers):
            q.put_nowait((event_kind, payload))

    def publish_event(self, turn_id: str, kind: str, payload: dict[str, Any]) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        if kind == "init":
            handle.init_payload = dict(payload)
            if payload.get("session_uuid") and not handle.session_uuid:
                handle.session_uuid = str(payload["session_uuid"])
            self._broadcast(handle, "init", handle.init_payload)
            return
        if kind == "trace":
            step_copy = dict(payload)
            step_id = str(step_copy.get("id") or "")
            replaced = False
            if step_id:
                for idx, existing in enumerate(handle.trace_steps):
                    if str(existing.get("id") or "") == step_id:
                        handle.trace_steps[idx] = step_copy
                        replaced = True
                        break
            if not replaced:
                handle.trace_steps.append(step_copy)
            self._broadcast(handle, "trace", step_copy)
            return
        if kind == "token":
            delta = str(payload.get("delta") or "")
            if delta:
                handle.streaming_text += delta
                self._broadcast(handle, "token", {"delta": delta})
            return
        if kind == "done":
            self.finish_done(turn_id, payload)
            return
        if kind == "error":
            self.finish_error(turn_id, payload)
            return
        handle.buffered_events.append((kind, dict(payload)))
        self._broadcast(handle, kind, dict(payload))

    def finish_done(self, turn_id: str, payload: dict[str, Any]) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        handle.status = "done"
        handle.final_payload = dict(payload)
        handle.finished_at = time.monotonic()
        self._broadcast(handle, "done", handle.final_payload)

    def finish_error(self, turn_id: str, error_payload: dict[str, Any]) -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status != "running":
            return
        handle.status = "error"
        handle.error_payload = dict(error_payload)
        handle.finished_at = time.monotonic()
        self._broadcast(handle, "error", handle.error_payload)

    def finish_cancelled(self, turn_id: str, message: str = "Response stopped by user.") -> None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.status in ("done", "error"):
            return
        already = handle.status == "cancelled"
        handle.status = "cancelled"
        handle.cancel_message = message
        handle.finished_at = handle.finished_at or time.monotonic()
        if not already:
            self._broadcast(
                handle,
                "cancelled",
                {"turn_id": handle.turn_id, "message": message},
            )

    def cancel(self, turn_id: str, *, project_uuid: str) -> CanvasTurnHandle | None:
        handle = self._turns.get(str(turn_id))
        if handle is None or handle.project_uuid != str(project_uuid):
            return None
        if handle.status == "running":
            self.finish_cancelled(handle.turn_id)
            if handle.task is not None and not handle.task.done():
                handle.task.cancel()
        return handle

    async def stream_events(
        self,
        handle: CanvasTurnHandle,
        *,
        keepalive_seconds: float = 8.0,
    ) -> AsyncIterator[tuple[str, Any]]:
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        handle.subscribers.add(queue)
        try:
            if handle.init_payload is not None:
                yield ("init", handle.init_payload)
            else:
                yield ("init", {"turn_id": handle.turn_id, "ai_message_uuid": handle.turn_id})
            for step in list(handle.trace_steps):
                yield ("trace", step)
            for ev_kind, ev_payload in list(handle.buffered_events):
                yield (ev_kind, ev_payload)
            if handle.streaming_text:
                yield ("token", {"delta": handle.streaming_text})

            if handle.status == "done" and handle.final_payload is not None:
                yield ("done", handle.final_payload)
                return
            if handle.status == "error" and handle.error_payload is not None:
                yield ("error", handle.error_payload)
                return
            if handle.status == "cancelled":
                yield (
                    "cancelled",
                    {
                        "turn_id": handle.turn_id,
                        "message": handle.cancel_message or "Response stopped by user.",
                    },
                )
                return

            while True:
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                except TimeoutError:
                    if handle.status == "done" and handle.final_payload is not None:
                        yield ("done", handle.final_payload)
                        return
                    if handle.status == "error" and handle.error_payload is not None:
                        yield ("error", handle.error_payload)
                        return
                    if handle.status == "cancelled":
                        yield (
                            "cancelled",
                            {
                                "turn_id": handle.turn_id,
                                "message": handle.cancel_message or "Response stopped by user.",
                            },
                        )
                        return
                    yield ("keepalive", None)
                    continue
                yield (kind, payload)
                if kind in ("done", "error", "cancelled"):
                    return
        finally:
            handle.subscribers.discard(queue)

    async def shutdown(self) -> None:
        for handle in list(self._turns.values()):
            if handle.task is not None and not handle.task.done():
                handle.task.cancel()
        tasks = [h.task for h in self._turns.values() if h.task is not None and not h.task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


canvas_turn_manager = CanvasTurnManager()
