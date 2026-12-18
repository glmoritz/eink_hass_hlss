"""The house: which entity each key drives, which sensors feed the screen, and how values read.

Lights come from the floorplan geometry (assets/apto.json `lights[].entity`); keys are numbered
in plan order left -> right (floorplan.ORDER), so BTN_1 is the leftmost badge on the plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from hass_hlss.render import floorplan as fp

_ENTITY = {li["name"]: li.get("entity") for li in fp.APTO["lights"]}

# footer slot i (BTN_{i+1}) -> (light name, entity or None)
KEYS: list[tuple[str, str | None]] = [(name, _ENTITY.get(name)) for name in fp.ORDER]
ALL_OFF = "switch.alllights"     # BTN_15 (top slot 6): "Apagar tudo"

# screen field -> (temperature entity, humidity entity)
SENSORS: dict[str, tuple[str | None, str | None]] = {
    "ext": ("sensor.atc6b02b0_temperature", "sensor.atc6b02b0_humidity"),
    "adega": ("sensor.acb08_pid_temperature_average", None),
    "coz": ("sensor.lywsd02811887_temperature", "sensor.lywsd02811887_humidity"),
    "sala": ("sensor.atc28ee36_temperature", "sensor.atc28ee36_humidity"),
    "gui": ("sensor.atc299ce1_temperature", "sensor.atc299ce1_humidity"),
    "quarto": ("sensor.atcd62b3c_temperature_2", "sensor.atcd62b3c_humidity_2"),
    "isa": (None, None),
    "churras": ("sensor.atc33b234_temperature", "sensor.atc33b234_humidity"),   # by the adega
    "cerveja": ("sensor.atccbb78b_temperature", None),                          # beer freezer
}
ROOM_FIELDS = ("coz", "sala", "gui", "quarto", "isa")



@dataclass(frozen=True)
class Room:
    """A room screen, opened by long-pressing the key of one of its lights."""
    id: str
    title: str
    plan: tuple[str, ...]                       # apto.json room ids the plan zooms to
    lights: tuple[str, ...]                     # light names, in key order
    climate: str                                # SENSORS field
    extras: tuple[tuple[str, str, str, str], ...] = ()   # (label, entity, text when on, when off)
    readings: tuple[tuple[str, str], ...] = ()           # (label, SENSORS field) extra temperatures

    @property
    def entities(self) -> list[str]:
        return [e for n in self.lights if (e := _ENTITY.get(n))]


HOME = "home"
SAVER = "saver"           # the idle screen (render/saver.py): not in SCREEN_CYCLE, any key leaves it
ROOMS: dict[str, Room] = {r.id: r for r in [
    Room("cozinha", "Cozinha", ("cozinha",), ("Cozinha",), "coz"),
    Room("sala", "Sala", ("estar", "salatv"), ("Spots", "Sala Fraca", "Sala Forte"), "sala",
         (("TV", "switch.tv_sala", "ligada", "desligada"),)),
    Room("isa", "Isa", ("isa",), ("HomeIsa",), "isa"),
    Room("quarto", "Quarto", ("quarto",), ("Quarto",), "quarto"),
    Room("gui", "Gui", ("homegui",), ("HomeGui",), "gui",
         (("PC", "switch.pc_gui", "ligado", "desligado"),)),
    Room("churras", "Churrasqueira", ("churras",), ("Churrasqueira",), "churras",
         readings=(("Adega", "adega"), ("Cerveja", "cerveja"), ("Lá fora", "ext"))),
]}
ROOM_OF = {n: r.id for r in ROOMS.values() for n in r.lights}           # light name -> room id
ROOM_ORDER = list(dict.fromkeys(ROOM_OF[n] for n in fp.ORDER))
SCREEN_CYCLE = [HOME, *ROOM_ORDER]                                       # ◀/▶ walk this, wrapping
assert set(ROOM_OF) == set(fp.ORDER), "every key needs a room"

LIGHT_ENTITIES = {e for _, e in KEYS if e}
SENSOR_ENTITIES = {e for pair in SENSORS.values() for e in pair if e}
EXTRA_ENTITIES = {x[1] for r in ROOMS.values() for x in r.extras}


def entities() -> set[str]:
    return LIGHT_ENTITIES | SENSOR_ENTITIES | EXTRA_ENTITIES | {ALL_OFF}


def bottom_enabled_mask() -> int:
    return sum(1 << i for i, (_, e) in enumerate(KEYS) if e)


def top_enabled_mask(screen: str = HOME) -> int:
    """Top slots with a key-cap. Every screen: ◀ ▶ (slots 3, 4). Home: "Apagar tudo" (6).
    Room: "Apagar cômodo" (6, if it has automated lights) and "Voltar" (7)."""
    if screen == SAVER:
        return 0                                          # no key-caps: any key wakes it
    nav = (1 << 3) | (1 << 4)
    room = ROOMS.get(screen)
    if room is None:
        return nav | (1 << 6)
    return nav | (1 << 7) | ((1 << 6) if room.entities else 0)


TOP_ENABLED_MASK = top_enabled_mask()


def _num(v: str | None) -> float | None:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def fmt_temp(v: str | None) -> str:
    x = _num(v)
    return "--°" if x is None else f"{x:.1f}°".replace(".", ",")


def fmt_hum(v: str | None, empty: str = "") -> str:
    x = _num(v)
    return empty if x is None else f"{round(x)}% umidade"


@dataclass(frozen=True)
class View:
    """Everything the screen shows; two equal Views render the same pixels."""
    lit: frozenset[str]
    temps: dict = field(hash=False)
    now: datetime            # truncated to the minute
    online: bool = True      # False: top bar says Home Assistant is unreachable
    extras: dict = field(default_factory=dict, hash=False)    # EXTRA_ENTITIES -> state

    def key(self) -> tuple:
        return (self.lit, tuple(sorted(self.temps.items())), self.now, self.online,
                tuple(sorted(self.extras.items())))


def view(states: dict[str, str], now: datetime, online: bool = True) -> View:
    lit = frozenset(name for name, e in KEYS if e and states.get(e) == "on")
    temps: dict = {}
    for k, (te, he) in SENSORS.items():
        t = fmt_temp(states.get(te)) if te else "--°"
        if k in ROOM_FIELDS:
            temps[k] = (t, fmt_hum(states.get(he)) if he else "")
        else:
            temps[k] = t
            if he:
                temps[k + "_h"] = fmt_hum(states.get(he), "--% umidade")
    inside = [x for k in ROOM_FIELDS if SENSORS[k][0] and (x := _num(states.get(SENSORS[k][0]))) is not None]
    temps["inside"] = fmt_temp(str(sum(inside) / len(inside))) if inside else "--°"   # the idle screen
    extras = {e: states.get(e) for e in EXTRA_ENTITIES}
    return View(lit, temps, now.replace(second=0, microsecond=0), online, extras)


def climate(room: Room, v: View) -> tuple[str, str]:
    """(temperature, humidity line) for a room screen."""
    if room.climate not in ROOM_FIELDS:                   # outside: plain fields
        return v.temps.get(room.climate, "--°"), v.temps.get(room.climate + "_h", "")
    t, h = v.temps.get(room.climate, ("--°", ""))
    has_sensor = SENSORS[room.climate][0] is not None
    return t, h or ("sem sensor" if not has_sensor else "--% umidade")


def extra_rows(room: Room, v: View) -> list[tuple[str, str]]:
    rows = [(label, v.temps.get(k, "--°")) for label, k in room.readings]
    for label, e, on, off in room.extras:
        st = v.extras.get(e)
        rows.append((label, on if st == "on" else off if st == "off" else "--"))
    return rows
