"""The 'Luzes' screen as a service: HA state -> 1-bit frame -> LLSS, and keys -> HA services.

Screens (per instance): 'home' (whole flat) and one per room (home.ROOMS).
  home   BTN_n toggle light n | BTN_n long = room of light n | BTN_15 all off | BTN_16 full refresh
  room   BTN_n toggle light n | BTN_n long = room of light n (its own room: back home)
         BTN_15 room lights off | BTN_16 back home
  both   BTN_12/BTN_13 (◀/▶) previous/next screen: home, then each room, wrapping
  A room screen nobody touched for ROOM_TIMEOUT_MIN minutes goes back home on the next minute tick.
  saver  with no key for SAVER_IDLE_MIN minutes, any screen gives way to the idle screen (big clock
         over the chessboard, temperature inside and out: render/saver.py). Any key, short or
         long, only wakes it back home. Both changes ask for a full refresh. It takes the place
         of the firmware's own saver, which never starts while frames come every minute.
  (The firmware sends either PRESS or LONG_PRESS for a key, never both.)

When frames are pushed:
  * a light changes in HA (any source: wall switch, app, automation) -> right away
  * a key is pressed -> right away, optimistically (the frame shows the new state before HA
    confirms; if HA doesn't confirm within OVERRIDE_TTL s the real state is drawn again)
  * every minute on the minute (clock); temperatures/humidity ride along with this tick
  * every FULL_REFRESH_EVERY_MIN minutes with the full_refresh hint (clears ghosting); BTN_16 on home too
Frames identical to the last one accepted by LLSS are not re-sent.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from PIL import Image

from hass_hlss import home, llss
from hass_hlss.config import Settings
from hass_hlss.ha import HomeAssistant
from hass_hlss.render import floorplan as fp
from hass_hlss.render import saver
from hass_hlss.schemas import BACK, NEXT, OFF, PREV, EventType, InputEvent, InputResponse, InputStatus
from hass_hlss.store import Instance, Store

log = logging.getLogger(__name__)

OVERRIDE_TTL = 10.0
ALL_PRESSED = frozenset(range(fp.BTN_N)) | {"prev", "next", "all", "esc"}
CACHE_MAX = 32


@dataclass
class Frame:
    png: bytes
    hash: str
    top_pressed: bytes | None
    bottom_pressed: bytes | None
    top_mask: int


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("1").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def render_view(v: home.View, screen: str = home.HOME, pressed=()) -> Image.Image:
    if screen == home.SAVER:
        return saver.render(v.now, v.temps.get("inside", "--°"), v.temps.get("ext", "--°"),
                            status=None if v.online else "Home Assistant fora do ar")
    status = None if v.online else "sem conexão"
    room = home.ROOMS.get(screen)
    if room is None:
        return fp.render(v.lit, pressed=pressed, temps=v.temps, now=v.now, status=status)
    return fp.render_room(room.title, room.plan, room.lights, home.climate(room, v), home.extra_rows(room, v),
                          lit=v.lit, pressed=pressed, now=v.now, status=status,
                          climate_title="Lá fora" if room.climate == "ext" else "Clima")


def build_frame(v: home.View, screen: str, top_h: int, bottom_h: int) -> Frame:
    img = render_view(v, screen)
    png = _png(img)
    top = bottom = None
    if (top_h or bottom_h) and screen != home.SAVER:      # the saver has no key-caps to press
        pr = render_view(v, screen, ALL_PRESSED)
        top = _png(pr.crop((0, 0, fp.W, top_h))) if top_h else None
        bottom = _png(pr.crop((0, fp.H - bottom_h, fp.W, fp.H))) if bottom_h else None
    return Frame(png, hashlib.sha256(png).hexdigest(), top, bottom, home.top_enabled_mask(screen))


class ScreenService:
    def __init__(self, settings: Settings, store: Store) -> None:
        self.settings = settings
        self.store = store
        self.tz = ZoneInfo(settings.tz)
        self.ha = HomeAssistant(settings.ha_url, settings.ha_token, home.entities(), self.on_ha_change)
        self._overrides: dict[str, tuple[str, float]] = {}   # entity -> (optimistic state, deadline)
        self._locks: dict[str, asyncio.Lock] = {}
        self._cache: dict[tuple, Frame] = {}
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ state -> frame
    @property
    def online(self) -> bool:
        return self.ha.connected.is_set()

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def view(self) -> home.View:
        t = time.monotonic()
        states = dict(self.ha.states)
        for e, (s, deadline) in list(self._overrides.items()):
            if deadline > t:
                states[e] = s
        return home.view(states, self.now(), self.online)

    async def frame(self, inst: Instance) -> Frame:
        v = self.view()
        d = inst.display
        key = (inst.screen, v.key(), d.top_strip_height, d.bottom_strip_height)
        if key in self._cache:
            return self._cache[key]
        f = await asyncio.to_thread(build_frame, v, inst.screen, d.top_strip_height, d.bottom_strip_height)
        if len(self._cache) >= CACHE_MAX:
            self._cache.clear()
        self._cache[key] = f
        return f

    async def push(self, inst: Instance, *, force: bool = False, full_refresh: bool = False) -> str | None:
        """Render and submit if the pixels changed (or forced). Returns LLSS's current frame_id."""
        lock = self._locks.setdefault(inst.instance_id, asyncio.Lock())
        async with lock:
            f = await self.frame(inst)
            if f.hash == inst.frame_hash and not (force or full_refresh):
                return inst.frame_id
            fid = await llss.submit_frame(
                inst, f.png, top_pressed=f.top_pressed, bottom_pressed=f.bottom_pressed,
                top_enabled_mask=f.top_mask if f.top_pressed else None,
                bottom_enabled_mask=home.bottom_enabled_mask() if f.bottom_pressed else None,
                full_refresh=full_refresh)
            inst.frame_id, inst.frame_hash, inst.frame_at = fid, f.hash, self.now().isoformat()
            log.info("frame %s -> %s [%s]%s", fid, inst.instance_id, inst.screen,
                     " (full refresh)" if full_refresh else "")
            return fid

    async def push_all(self, **kw) -> None:
        await self.push_all_safe(self.store.all(), **kw)

    async def push_all_safe(self, insts: list[Instance], **kw) -> None:
        for inst in insts:
            try:
                await self.push(inst, **kw)
            except Exception as exc:  # noqa: BLE001 - one bad instance must not stop the others
                log.warning("push to %s failed: %s", inst.instance_id, exc)

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ loops / events
    async def on_ha_change(self, changed: set[str]) -> None:
        for e in changed:
            self._overrides.pop(e, None)       # HA has spoken: drop the optimistic value
        if changed & (home.LIGHT_ENTITIES | home.EXTRA_ENTITIES | {home.ALL_OFF}):
            self.spawn(self.push_all())        # don't hold up the HA websocket reader
        # sensor-only changes wait for the minute tick

    async def clock(self) -> None:
        """Re-render on every wall-clock minute; flag a full refresh every N minutes."""
        every = self.settings.full_refresh_every_min
        while True:
            n = self.now()
            await asyncio.sleep(60 - n.second - n.microsecond / 1e6 + 0.2)
            n = self.now()
            full = bool(every) and (n.hour * 60 + n.minute) % every == 0
            self.expire_rooms()
            dozing = self.enter_saver()
            await self.push_all_safe(dozing, full_refresh=True)
            ids = {i.instance_id for i in dozing}
            await self.push_all_safe([i for i in self.store.all() if i.instance_id not in ids], full_refresh=full)

    def expire_rooms(self) -> None:
        """Room screens left alone for ROOM_TIMEOUT_MIN go back home."""
        timeout = self.settings.room_timeout_min * 60
        for inst in self.store.all():
            if timeout and inst.screen != home.HOME and time.monotonic() - inst.screen_at >= timeout:
                log.info("%s: %s idle, back home", inst.instance_id, inst.screen)
                inst.screen = home.HOME

    def enter_saver(self) -> list[Instance]:
        """Instances with no key for SAVER_IDLE_MIN go to the idle screen; returns those that just did."""
        idle = self.settings.saver_idle_min * 60
        dozing = []
        for inst in self.store.all():
            if idle and inst.screen != home.SAVER and time.monotonic() - inst.key_at >= idle:
                log.info("%s: no key for %d min, idle screen", inst.instance_id, self.settings.saver_idle_min)
                inst.screen, inst.screen_at = home.SAVER, time.monotonic()
                dozing.append(inst)
        return dozing

    async def start(self) -> None:
        self.spawn(self.clock())
        if self.settings.ha_token:
            self.spawn(self.ha.run())          # first HA snapshot pushes every instance
        else:
            log.error("HA_TOKEN is not set: running without Home Assistant")
            self.spawn(self.push_all())

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    # ------------------------------------------------------------------ keys
    async def _command(self, domain: str, service: str, entity: str | list[str],
                       optimistic: dict[str, str]) -> None:
        try:
            await self.ha.call_service(domain, service, entity)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s.%s %s failed: %s", domain, service, entity, exc)
            for e in optimistic:
                self._overrides.pop(e, None)
            await self.push_all()
            return
        await asyncio.sleep(OVERRIDE_TTL)           # HA never reported the change: show the truth
        if any(e in self._overrides for e in optimistic):
            for e in optimistic:
                self._overrides.pop(e, None)
            await self.push_all()

    async def _act(self, inst: Instance, domain: str, service: str, entity: str | list[str],
                   optimistic: dict[str, str]) -> InputResponse:
        deadline = time.monotonic() + OVERRIDE_TTL + 5
        for e, s in optimistic.items():
            self._overrides[e] = (s, deadline)
        self.spawn(self._command(domain, service, entity, optimistic))
        fid = await self.push(inst)
        others = [i for i in self.store.all() if i.instance_id != inst.instance_id]
        for o in others:
            self.spawn(self.push(o))
        return InputResponse(status=InputStatus.NEW_FRAME, frame_id=fid, message=f"{domain}.{service} {entity}")

    async def show(self, inst: Instance, screen: str) -> InputResponse:
        inst.screen, inst.screen_at = screen, time.monotonic()
        fid = await self.push(inst)
        return InputResponse(status=InputStatus.NEW_FRAME, frame_id=fid, message=f"screen {screen}")

    async def handle_input(self, inst: Instance, ev: InputEvent) -> InputResponse:
        b, kind = ev.button, ev.event_type
        inst.key_at = time.monotonic()
        if inst.screen == home.SAVER:                       # any key only wakes it
            inst.screen, inst.screen_at = home.HOME, time.monotonic()
            fid = await self.push(inst, full_refresh=True)
            return InputResponse(status=InputStatus.NEW_FRAME, frame_id=fid, message="wake")
        room = home.ROOMS.get(inst.screen)
        if room:
            inst.screen_at = time.monotonic()       # touching the screen keeps the room open
        n = int(b.value.removeprefix("BTN_"))
        key = n - 1 if n <= fp.BTN_N else None                 # bottom-row light key, 0..7
        if kind == EventType.LONG_PRESS:
            if key is None:
                return InputResponse(status=InputStatus.NO_CHANGE)
            target = home.ROOM_OF[home.KEYS[key][0]]
            return await self.show(inst, home.HOME if target == inst.screen else target)
        if kind != EventType.PRESS:
            return InputResponse(status=InputStatus.NO_CHANGE)
        if b == BACK:
            if room:
                return await self.show(inst, home.HOME)
            fid = await self.push(inst, force=True, full_refresh=True)   # repaint, with a flashing refresh
            return InputResponse(status=InputStatus.NEW_FRAME, frame_id=fid, message="full refresh")
        if b in (PREV, NEXT):
            i = home.SCREEN_CYCLE.index(inst.screen) + (1 if b == NEXT else -1)
            return await self.show(inst, home.SCREEN_CYCLE[i % len(home.SCREEN_CYCLE)])
        if b != OFF and key is None:                          # BTN_11, BTN_14: unused here
            return InputResponse(status=InputStatus.NO_CHANGE)
        if not self.online:
            return InputResponse(status=InputStatus.ERROR, message="home assistant offline",
                                 notice="Home Assistant fora do ar")
        if b == OFF:
            if room:
                ents = room.entities
                if not ents:
                    return InputResponse(status=InputStatus.NO_CHANGE, notice=f"{room.title}: sem automação")
                domains = {e.split(".")[0] for e in ents}
                domain = domains.pop() if len(domains) == 1 else "homeassistant"
                return await self._act(inst, domain, "turn_off", ents, {e: "off" for e in ents})
            lit_now = self.view().lit
            lit = [e for name, e in home.KEYS if e and name in lit_now]
            return await self._act(inst, "switch", "turn_off", home.ALL_OFF, {e: "off" for e in lit})
        name, entity = home.KEYS[key]
        if not entity:
            return InputResponse(status=InputStatus.NO_CHANGE, notice=f"{fp.LIGHTS[name]['label']}: sem automação")
        on = name in self.view().lit
        return await self._act(inst, entity.split(".")[0], "turn_off" if on else "turn_on", entity,
                               {entity: "off" if on else "on"})
