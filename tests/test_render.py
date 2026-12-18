import io
from datetime import datetime

from PIL import Image

from hass_hlss import home
from hass_hlss.render import floorplan as fp
from hass_hlss.screen import build_frame

NOW = datetime(2026, 12, 5, 14, 37)


def test_keys_follow_plan_order():
    names = [n for n, _ in home.KEYS]
    assert names == fp.ORDER and len(names) == 8
    xs = [fp.LIGHTS[n]["badge"][0] for n in names]
    assert xs == sorted(xs)


def test_enabled_mask_skips_lights_without_entity():
    mask = home.bottom_enabled_mask()
    for i, (_, e) in enumerate(home.KEYS):
        assert bool(mask >> i & 1) == bool(e)


def test_formatting():
    assert home.fmt_temp("23.44") == "23,4°"
    assert home.fmt_temp("unavailable") == "--°"
    assert home.fmt_hum("64.6") == "65% umidade"
    assert home.fmt_hum(None) == ""


def test_view_and_frame():
    e = home.KEYS[0][1]
    v = home.view({e: "on", "sensor.atc6b02b0_temperature": "21.2"}, NOW)
    assert v.lit == {home.KEYS[0][0]} and v.temps["ext"] == "21,2°" and v.temps["isa"] == ("--°", "")
    f = build_frame(v, home.HOME, 50, 50)
    img = Image.open(io.BytesIO(f.png))
    assert img.size == (800, 480) and img.mode == "1"
    assert Image.open(io.BytesIO(f.bottom_pressed)).size == (800, 50)
    assert Image.open(io.BytesIO(f.top_pressed)).size == (800, 50)
    # same view -> same pixels; a light change -> different pixels
    assert build_frame(v, home.HOME, 0, 0).hash == f.hash
    assert build_frame(home.view({}, NOW), home.HOME, 0, 0).hash != f.hash


def test_every_key_has_a_room_and_rooms_render():
    assert [home.ROOM_OF[n] for n, _ in home.KEYS][0] == "cozinha"
    assert home.ROOM_ORDER == ["cozinha", "sala", "isa", "quarto", "gui", "churras"]
    v = home.view({home.KEYS[1][1]: "on", "switch.tv_sala": "on"}, NOW)
    hashes = set()
    for room in home.ROOMS:
        f = build_frame(v, room, 50, 50)
        assert Image.open(io.BytesIO(f.png)).size == (800, 480)
        assert f.top_mask & (1 << 7)                       # BTN_16 = back
        hashes.add(f.hash)
    assert len(hashes) == len(home.ROOMS)
    # ◀ ▶ + "Voltar"; no automated light, so no "Apagar cômodo"
    assert home.top_enabled_mask("isa") == (1 << 3) | (1 << 4) | (1 << 7)
    assert home.extra_rows(home.ROOMS["sala"], v) == [("TV", "ligada")]
    assert home.climate(home.ROOMS["isa"], v) == ("--°", "sem sensor")


def test_saver_is_pure_bw_and_shows_both_temps():
    from datetime import datetime

    from hass_hlss import home
    from hass_hlss.render import saver
    img = saver.render(datetime(2026, 12, 17, 21, 4), "24,6°", "19,8°")
    assert img.size == (800, 480) and img.mode == "1"
    assert set(img.convert("L").getdata()) <= {0, 255}
    # the digits' box is mostly white halo with black segments, over the hatched board
    box = img.crop((200, 170, 600, 310)).convert("L")
    black = sum(1 for p in box.getdata() if p == 0) / (box.width * box.height)
    assert 0.1 < black < 0.6
    v = home.view({home.SENSORS["coz"][0]: "24", home.SENSORS["sala"][0]: "25",
                   home.SENSORS["ext"][0]: "19.8"}, datetime(2026, 12, 17, 21, 4))
    assert v.temps["inside"] == "24,5°" and v.temps["ext"] == "19,8°"
    assert home.view({}, datetime(2026, 12, 17)).temps["inside"] == "--°"
