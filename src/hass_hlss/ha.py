"""Minimal Home Assistant websocket client: live states of a fixed entity list + service calls.

Uses `subscribe_entities` (the compressed stream the HA frontend uses): the first event carries
every subscribed entity under "a", later ones carry changes under "c" ({"+": {"s": state}}) and
removals under "r". Only the state string is kept.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

import websockets

log = logging.getLogger(__name__)

OnChange = Callable[[set[str]], Awaitable[None]]


class HAError(RuntimeError):
    pass


class HAAuthError(HAError):
    """Bad token. Retried slowly: HA's ip_ban would otherwise lock this host out."""


AUTH_RETRY_S = 300


class HomeAssistant:
    def __init__(self, url: str, token: str, entity_ids: Iterable[str], on_change: OnChange | None = None):
        base = url.rstrip("/")
        self.ws_url = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/api/websocket"
        self.token = token
        self.entity_ids = sorted(set(entity_ids))
        self.on_change = on_change
        self.states: dict[str, str] = {}
        self.connected = asyncio.Event()
        self._ws: Any = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}

    # ------------------------------------------------------------------ connection loop
    async def run(self) -> None:
        """Connect, subscribe and dispatch forever; reconnects with backoff."""
        delay = 1.0
        while True:
            wait = None
            try:
                async with websockets.connect(self.ws_url, max_size=None, ping_interval=30) as ws:
                    await self._auth(ws)
                    self._ws = ws
                    sub = next(self._ids)
                    await ws.send(json.dumps({"id": sub, "type": "subscribe_entities",
                                              "entity_ids": self.entity_ids}))
                    log.info("home assistant connected, %d entities", len(self.entity_ids))
                    delay = 1.0
                    async for raw in ws:
                        await self._dispatch(json.loads(raw), sub)
            except asyncio.CancelledError:
                raise
            except HAAuthError as exc:
                log.error("home assistant rejected HA_TOKEN (%s); retrying in %d s", exc, AUTH_RETRY_S)
                wait = AUTH_RETRY_S
            except Exception as exc:  # noqa: BLE001 - any failure means reconnect
                log.warning("home assistant connection lost: %s", exc)
            finally:
                self._ws = None
                self.connected.clear()
                for fut in self._pending.values():
                    if not fut.done():
                        fut.set_exception(HAError("disconnected"))
                self._pending.clear()
            await asyncio.sleep(wait or delay)
            delay = min(delay * 2, 30)

    async def _auth(self, ws: Any) -> None:
        hello = json.loads(await ws.recv())
        if hello.get("type") != "auth_required":
            raise HAError(f"unexpected greeting: {hello}")
        await ws.send(json.dumps({"type": "auth", "access_token": self.token}))
        res = json.loads(await ws.recv())
        if res.get("type") != "auth_ok":
            raise HAAuthError(res.get("message", res))

    async def _dispatch(self, msg: dict, sub: int) -> None:
        if msg.get("type") == "result":
            fut = self._pending.pop(msg.get("id"), None)
            if fut and not fut.done():
                if msg.get("success"):
                    fut.set_result(msg.get("result"))
                else:
                    fut.set_exception(HAError(str(msg.get("error"))))
            return
        if msg.get("type") != "event" or msg.get("id") != sub:
            return
        changed = self.apply(msg["event"])
        if not self.connected.is_set():
            self.connected.set()
            changed |= set(self.entity_ids)        # first snapshot: everything is new
        if changed and self.on_change:
            await self.on_change(changed)

    def apply(self, ev: dict) -> set[str]:
        """Fold one subscribe_entities event into self.states; return the entity ids whose state changed."""
        changed: set[str] = set()
        for eid, full in ev.get("a", {}).items():
            if self.states.get(eid) != full.get("s"):
                self.states[eid] = full.get("s")
                changed.add(eid)
        for eid, diff in ev.get("c", {}).items():
            new = diff.get("+", {}).get("s")
            if new is not None and self.states.get(eid) != new:
                self.states[eid] = new
                changed.add(eid)
        for eid in ev.get("r", []):
            if self.states.pop(eid, None) is not None:
                changed.add(eid)
        return changed

    # ------------------------------------------------------------------ commands
    async def call_service(self, domain: str, service: str, entity_id: str | list[str],
                           timeout: float = 10) -> Any:
        if self._ws is None:
            raise HAError("not connected to home assistant")
        mid = next(self._ids)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        await self._ws.send(json.dumps({"id": mid, "type": "call_service", "domain": domain,
                                        "service": service, "target": {"entity_id": entity_id}}))
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(mid, None)
