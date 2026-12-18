# HLSS – Home Assistant e-Ink screen

A **High Level Screen Service** for the LLSS e-ink terminal (800×480, 1-bit). It shows the flat's
floorplan with every light, the climate sensors and a clock, and lets the eight bottom buttons
switch the eight lights. Sibling of [eink_lichess_hlss](../eink_lichess_hlss); same contract
(`eink_llss/hlss_openapi.yaml`), same design system (golden-age Mac: Chicago/Geneva, 2-px boxes,
hard shadows, Bayer dither instead of gray, pt-BR copy).

![screen](docs/screen.png)

## The screen: "Luzes"

* **Planta** – walls, furniture and one numbered badge per light. Off: white disc. On: black disc
  with rays, and the room gets a light dot-dither.
* **Bottom strip** – one key per light, **numbered in the order the badges appear left → right on
  the plan**. Each key repeats the badge and carries a mini-map with the light's room in black.
* **Lá fora / Dentro** – temperature and humidity (outside, adega, each room).
* **Agora** – clock and date; the screen re-renders once a minute.

| Key | Action |
|---|---|
| BTN_1 … BTN_8 | toggle that light (Cozinha, Spots, Isa, Fraca, Forte, Quarto, Gui, Churras) |
| BTN_12 / BTN_13 (top ◀ ▶) | previous / next screen: home, then each room, wrapping (long press = LLSS switches app) |
| BTN_15 (top, "Apagar tudo") | `switch.turn_off switch.alllights` |
| BTN_16 | repaint with a full (flashing) refresh |
| BTN_n held (LONG_PRESS) | open the room screen of light n |

The top strip holds key-caps only (keys are named by position; see the chess repo's
`docs/INTERFACE_DESIGN.md` §4). "Luzes" titles the plan window, and the count of lit lights
sits under the plan legend.

Isa has no automated light yet: its key is disabled in the enabled mask and answers with a notice.

## Room screens

Holding a light's key opens its room: the plan zoomed on the room (neighbours faded), its
temperature and humidity, its lights with their state, and extras (Sala: TV, Gui: PC). Rooms are
defined in `home.ROOMS`: Cozinha, Sala (Spots, Fraca, Forte), Isa, Quarto, Gui, Churrasqueira.

| Key | Action |
|---|---|
| BTN_1 … BTN_8 | still toggle their light (same footer as home) |
| BTN_n held | open that light's room; holding a key of the room you're in goes home |
| BTN_12 / BTN_13 (top ◀ ▶) | previous / next screen (home, rooms) |
| BTN_15 (top, "Apagar cômodo") | turn off this room's lights |
| BTN_16 (top, "Voltar") | back home |

The room's name and the clock title the plan window.

A room left alone for `ROOM_TIMEOUT_MIN` minutes (default 5) goes back home on the next minute tick.
`/preview.png?room=sala` renders a room.

## Idle screen

With no key pressed for `SAVER_IDLE_MIN` minutes (default 10), the screen gives way to a big
clock over the case's chessboard, with the date and the temperature inside (the average of the
room sensors) and outside. Any key, short or long, only wakes it back home; both changes flash a
full refresh. It is the firmware's own screensaver redrawn here (same board, DSEG7 digits, haloed
text): the firmware's saver waits for 10 minutes without a frame, which never happens while
this app sends one every minute. `/preview.png?room=saver` renders it.

## How it works

```
 HA ──websocket (subscribe_entities)──▶ hass_hlss ──PNG frames──▶ LLSS ──▶ device
 HA ◀──────────── call_service ──────── hass_hlss ◀── key events ── LLSS ◀── device
```

* One long-lived websocket to Home Assistant keeps the states of the ~20 entities it needs.
* Frames are pushed when a light changes (from anywhere), when a key is pressed, and on every
  wall-clock minute (clock + sensors). Identical frames are not re-sent; LLSS diffs the rest.
* Key presses are **optimistic**: the new frame (with the light flipped) goes back in the input
  response, then the service call runs; if HA does not confirm within 10 s the real state is drawn.
* Every `FULL_REFRESH_EVERY_MIN` minutes the frame carries the `full_refresh` hint (ghosting).
* Pressed-state strips and enabled masks are sent with each frame for on-device press feedback.
* No database: registered instances (callbacks + display) live in `$DATA_DIR/instances.json`.

## Layout

```
src/hass_hlss/
  main.py        FastAPI app: HLSS contract under /api/instances, /health, /preview.png
  screen.py      state → frame → LLSS; keys → HA services; minute clock
  ha.py          Home Assistant websocket client
  home.py        the house: key → entity, sensors, number formatting
  llss.py        LLSS callbacks (frame upload, notify)
  security.py    shared-key JWTs (LLSS ↔ HLSS)
  store.py       instances.json
  render/floorplan.py   the 1-bit renderer (port of home-assistant-planta/eink/floorplan_eink.py)
  render/saver.py       the idle screen; assets/saver_board.png is hello_eink's src/saver_board.bin
  render/assets/        apto.json (plan geometry + light entities), Chicago/Geneva fonts
```

The plan geometry and the light → entity mapping come from `render/assets/apto.json`, a copy of
`home-assistant-planta/sh3d/apto.json` (the Sweet Home 3D source of truth). Sensors and the
"all off" switch are in `home.py`.

## Develop

```bash
make venv          # .venv with dev deps
make test          # pytest
make preview       # out/online.png, out/offline.png, out/pressed.png (no HA, no LLSS)
cp .env.example .env   # HA_TOKEN, HLSS_SHARED_KEY
make run           # http://localhost:8000/preview.png shows the live screen
```

Deployment: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
