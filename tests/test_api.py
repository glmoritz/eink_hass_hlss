"""API contract with LLSS and HA faked out."""
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from hass_hlss import home, llss
from hass_hlss.security import create_llss_token

INIT = {"instance_id": "inst-1",
        "callbacks": {"frames": "http://llss/api/instances/inst-1/frames",
                      "inputs": "http://llss/api/instances/inst-1/inputs",
                      "notify": "http://llss/api/instances/inst-1/notify"},
        "display": {"width": 800, "height": 480, "bit_depth": 1,
                    "top_strip_height": 50, "bottom_strip_height": 50}}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from hass_hlss import config
    config.get_settings.cache_clear()
    import importlib

    import hass_hlss.main as main
    main = importlib.reload(main)

    frames = []

    async def fake_submit(inst, png, **kw):
        frames.append((inst.instance_id, png, kw))
        return f"f{len(frames)}"

    calls = []

    async def fake_call(domain, service, entity, timeout=10):
        calls.append((domain, service, entity))

    monkeypatch.setattr(llss, "submit_frame", fake_submit)
    main.screen.ha.call_service = fake_call
    main.screen.ha.connected.set()
    main.screen.ha.states.update({e: "off" for e in home.LIGHT_ENTITIES})
    with TestClient(main.app) as c:
        c.headers["Authorization"] = f"Bearer {create_llss_token('llss_admin', 'llss')}"
        yield c, main, frames, calls


def press(c, button, kind="PRESS"):
    return c.post("/api/instances/inst-1/inputs",
                  json={"button": button, "event_type": kind,
                        "timestamp": datetime.now(UTC).isoformat()})


def test_auth_required(app):
    c, *_ = app
    assert c.post("/api/instances/init", json=INIT, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_init_pushes_first_frame(app):
    c, main, frames, _ = app
    r = c.post("/api/instances/init", json=INIT)
    assert r.json() == {"status": "initialized", "needs_configuration": False, "configuration_url": None}
    assert frames and frames[-1][0] == "inst-1"
    kw = frames[-1][2]
    assert kw["full_refresh"] and kw["bottom_pressed"] and kw["bottom_enabled_mask"] == home.bottom_enabled_mask()
    assert c.get("/api/instances/inst-1/status").json()["ready"] is True
    assert (main.settings.data_dir / "instances.json").exists()


def test_key_toggles_light_optimistically(app):
    c, main, frames, calls = app
    c.post("/api/instances/init", json=INIT)
    n = len(frames)
    r = press(c, "BTN_1").json()
    assert r["status"] == "NEW_FRAME" and r["frame_id"] == f"f{n + 1}"
    name, entity = home.KEYS[0]
    assert name in main.screen.view().lit
    # HA confirms -> override dropped, same pixels, nothing re-sent
    main.screen.ha.states[entity] = "on"
    c.portal.call(main.screen.on_ha_change, {entity})
    assert entity not in main.screen._overrides and name in main.screen.view().lit
    assert len(frames) == n + 1
    assert ("switch", "turn_on", entity) in calls


def test_key_without_entity_and_other_events(app):
    c, _, frames, calls = app
    c.post("/api/instances/init", json=INIT)
    idx = next(i for i, (_, e) in enumerate(home.KEYS) if not e)
    r = press(c, f"BTN_{idx + 1}").json()
    assert r["status"] == "NO_CHANGE" and "sem automação" in r["notice"]
    assert press(c, "BTN_1", "RELEASE").json()["status"] == "NO_CHANGE"
    assert press(c, "BTN_11").json()["status"] == "NO_CHANGE"          # no app menu here
    assert press(c, "BTN_14").json()["status"] == "NO_CHANGE"
    assert press(c, "BTN_15", "LONG_PRESS").json()["status"] == "NO_CHANGE"
    for gone in ("ENTER", "ESC", "HL_LEFT", "HL_RIGHT", "BTN_9", "BTN_10"):
        assert press(c, gone).status_code == 422
    n = len(frames)
    assert press(c, "BTN_16").json()["status"] == "NEW_FRAME" and frames[n][2]["full_refresh"]


def test_enter_turns_everything_off(app):
    c, main, frames, calls = app
    c.post("/api/instances/init", json=INIT)
    main.screen.ha.states[home.KEYS[1][1]] = "on"
    r = press(c, "BTN_15").json()
    assert r["status"] == "NEW_FRAME" and not main.screen.view().lit


def test_offline_refuses_keys(app):
    c, main, *_ = app
    c.post("/api/instances/init", json=INIT)
    main.screen.ha.connected.clear()
    r = press(c, "BTN_1").json()
    assert r["status"] == "ERROR" and r["notice"]


def test_delete(app):
    c, *_ = app
    c.post("/api/instances/init", json=INIT)
    assert c.delete("/api/instances/inst-1").status_code == 204
    assert c.delete("/api/instances/inst-1").status_code == 404


def test_init_without_strip_heights_still_sends_pressed_strips(app):
    c, _, frames, _ = app
    body = {**INIT, "display": {"width": 800, "height": 480, "bit_depth": 1, "partial_refresh": False}}
    c.post("/api/instances/init", json=body)
    kw = frames[-1][2]
    assert kw["top_pressed"] and kw["bottom_pressed"]
    assert kw["top_enabled_mask"] == (1 << 3) | (1 << 4) | (1 << 6)       # ◀ ▶ "Apagar tudo"


def test_llss_base_url_overrides_callbacks(monkeypatch):
    from hass_hlss import config
    from hass_hlss.schemas import Callbacks, Display
    from hass_hlss.store import Instance
    inst = Instance("inst-9", Callbacks(frames="http://localhost:80/api/instances/inst-9/frames",
                                        inputs="x", notify="y"), Display())
    monkeypatch.setenv("LLSS_BASE_URL", "")
    config.get_settings.cache_clear()
    assert llss.callback_url(inst, "frames") == "http://localhost:80/api/instances/inst-9/frames"
    monkeypatch.setenv("LLSS_BASE_URL", "http://eink-llss.tutu.lan")
    config.get_settings.cache_clear()
    assert llss.callback_url(inst, "frames") == "http://eink-llss.tutu.lan/api/instances/inst-9/frames"
    config.get_settings.cache_clear()


def test_long_press_opens_room(app):
    c, main, frames, calls = app
    c.post("/api/instances/init", json=INIT)
    inst = main.store.get("inst-1")
    sala = home.KEYS.index(next(k for k in home.KEYS if k[0] == "Sala Forte")) + 1
    r = press(c, f"BTN_{sala}", "LONG_PRESS").json()
    assert r["status"] == "NEW_FRAME" and inst.screen == "sala"
    assert frames[-1][2]["top_enabled_mask"] == (1 << 3) | (1 << 4) | (1 << 6) | (1 << 7)
    assert c.get("/api/instances/inst-1/status").json()["active_screen"] == "sala"
    # ◀/▶ (BTN_12/BTN_13) walk home + the rooms, BTN_16 goes home
    press(c, "BTN_13")
    assert inst.screen == "isa"
    press(c, "BTN_12")
    press(c, "BTN_12")
    assert inst.screen == "cozinha"
    # a short press still toggles its light, and stays in the room
    n = len(calls)
    press(c, "BTN_2")
    assert inst.screen == "cozinha" and calls[n][1] == "turn_on"
    assert press(c, "BTN_16").json()["status"] == "NEW_FRAME" and inst.screen == "home"
    # long press on the room you're in goes home too
    press(c, "BTN_1", "LONG_PRESS")
    assert inst.screen == "cozinha"
    press(c, "BTN_1", "LONG_PRESS")
    assert inst.screen == "home"


def test_enter_in_room_turns_its_lights_off(app):
    c, main, frames, calls = app
    c.post("/api/instances/init", json=INIT)
    room = home.ROOMS["sala"]
    for e in room.entities:
        main.screen.ha.states[e] = "on"
    main.screen.ha.states[home.KEYS[0][1]] = "on"           # cozinha stays on
    press(c, "BTN_2", "LONG_PRESS")
    press(c, "BTN_15")
    assert calls[-1] == ("switch", "turn_off", room.entities)
    assert main.screen.view().lit == {home.KEYS[0][0]}


def test_room_times_out(app):
    c, main, *_ = app
    c.post("/api/instances/init", json=INIT)
    inst = main.store.get("inst-1")
    press(c, "BTN_6", "LONG_PRESS")
    assert inst.screen == "quarto"
    main.screen.expire_rooms()
    assert inst.screen == "quarto"
    inst.screen_at -= main.settings.room_timeout_min * 60
    main.screen.expire_rooms()
    assert inst.screen == "home"


def test_prev_next_cycle_home_and_rooms(app):
    c, main, *_ = app
    c.post("/api/instances/init", json=INIT)
    inst = main.store.get("inst-1")
    press(c, "BTN_12")                                   # ◀ from home: the last room
    assert inst.screen == home.ROOM_ORDER[-1]
    press(c, "BTN_13")                                   # ▶ wraps back home
    assert inst.screen == home.HOME
    press(c, "BTN_13")
    assert inst.screen == home.ROOM_ORDER[0]


def test_idle_screen_after_no_key_and_any_key_wakes(app):
    c, main, frames, calls = app
    c.post("/api/instances/init", json=INIT)
    inst = main.store.get("inst-1")
    press(c, "BTN_6", "LONG_PRESS")                      # a room, so the wake visibly goes home
    assert main.screen.enter_saver() == []               # a key just now: not idle
    inst.key_at -= main.settings.saver_idle_min * 60
    assert main.screen.enter_saver() == [inst]
    assert inst.screen == home.SAVER
    assert main.screen.enter_saver() == []               # already there

    n = len(frames)
    r = press(c, "BTN_1")                                # would toggle a light: here it only wakes
    assert r.json()["status"] == "NEW_FRAME" and r.json()["message"] == "wake"
    assert inst.screen == home.HOME and calls == []
    assert frames[n][2]["full_refresh"] is True

    inst.key_at -= main.settings.saver_idle_min * 60
    main.screen.enter_saver()
    press(c, "BTN_13", "LONG_PRESS")                     # long presses wake it too
    assert inst.screen == home.HOME


def test_idle_screen_frame(app):
    c, main, frames, _ = app
    c.post("/api/instances/init", json=INIT)
    inst = main.store.get("inst-1")
    inst.key_at -= main.settings.saver_idle_min * 60
    main.screen.enter_saver()
    import asyncio
    asyncio.run(main.screen.push(inst, full_refresh=True))
    _, png, kw = frames[-1]
    assert kw["top_pressed"] is None and kw["bottom_pressed"] is None   # no key-caps to press
    assert home.top_enabled_mask(home.SAVER) == 0
