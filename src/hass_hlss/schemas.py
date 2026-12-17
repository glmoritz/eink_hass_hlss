"""Request/response bodies of the HLSS contract (eink_llss/hlss_openapi.yaml)."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel


class Callbacks(BaseModel):
    frames: str
    inputs: str
    notify: str


class Display(BaseModel):
    width: int = 800
    height: int = 480
    bit_depth: int = 1
    # LLSS's init doesn't send these yet: default to the fixed 50-px button grid (same as the chess HLSS)
    top_strip_height: int = 50
    bottom_strip_height: int = 50


class InitRequest(BaseModel):
    instance_id: str
    callbacks: Callbacks
    display: Display


class InitResponse(BaseModel):
    status: str = "initialized"
    needs_configuration: bool = False
    configuration_url: str | None = None


class InstanceStatus(BaseModel):
    instance_id: str
    ready: bool
    needs_configuration: bool = False
    configuration_url: str | None = None
    active_screen: str = "luzes"


class Button(str, Enum):
    BTN_1 = "BTN_1"
    BTN_2 = "BTN_2"
    BTN_3 = "BTN_3"
    BTN_4 = "BTN_4"
    BTN_5 = "BTN_5"
    BTN_6 = "BTN_6"
    BTN_7 = "BTN_7"
    BTN_8 = "BTN_8"
    # Top row, by position (cells 2..7). BTN_9 has no key and BTN_10 is the
    # device's menu key, so neither is ever sent.
    BTN_11 = "BTN_11"
    BTN_12 = "BTN_12"
    BTN_13 = "BTN_13"
    BTN_14 = "BTN_14"
    BTN_15 = "BTN_15"
    BTN_16 = "BTN_16"


# Top-row roles (docs/INTERFACE_DESIGN.md §4 in eink_lichess_hlss): 12/13 are
# every app's ◀/▶, 15/16 this app's context keys. BTN_11 (app menu) and
# BTN_14 are unused here.
PREV = Button.BTN_12        # ◀ previous screen: home <- rooms
NEXT = Button.BTN_13        # ▶ next screen
OFF = Button.BTN_15         # "Apagar tudo" / "Apagar cômodo"
BACK = Button.BTN_16        # room: back home; home: repaint with a full refresh


class EventType(str, Enum):
    PRESS = "PRESS"
    LONG_PRESS = "LONG_PRESS"
    RELEASE = "RELEASE"


class InputEvent(BaseModel):
    button: Button
    event_type: EventType
    timestamp: datetime | None = None


class InputStatus(str, Enum):
    NEW_FRAME = "NEW_FRAME"
    NO_CHANGE = "NO_CHANGE"
    POLL = "POLL"
    ERROR = "ERROR"


class InputResponse(BaseModel):
    status: InputStatus
    frame_id: str | None = None
    poll_after_ms: int | None = None
    message: str | None = None   # debug only, not shown on the device
    notice: str | None = None    # short toast the device flashes


class FrameMetadata(BaseModel):
    instance_id: str
    has_frame: bool
    frame_id: str | None = None
    frame_hash: str | None = None
    screen_type: str | None = None
    width: int | None = None
    height: int | None = None
    created_at: datetime | None = None


class FrameSendResponse(BaseModel):
    status: str  # sent | no_frame | scheduled
    frame_id: str | None = None


class Health(BaseModel):
    status: str
    version: str
    home_assistant: str
    instances: int
