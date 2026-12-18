"""FastAPI app: the HLSS contract under /api (called by LLSS only), plus /health and /preview.png."""

from __future__ import annotations

import asyncio
import io
import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Response, status
from PIL import Image

from hass_hlss import __version__, home
from hass_hlss.config import get_settings
from hass_hlss.schemas import (
    FrameMetadata,
    FrameSendResponse,
    Health,
    InitRequest,
    InitResponse,
    InputEvent,
    InputResponse,
    InstanceStatus,
)
from hass_hlss.screen import ScreenService, render_view
from hass_hlss.security import require_llss_auth
from hass_hlss.store import Instance, Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()
store = Store(settings.data_dir)
screen = ScreenService(settings, store)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await screen.start()
    yield
    await screen.stop()


app = FastAPI(title="HLSS - Home Assistant e-Ink screen", version=__version__, lifespan=lifespan)
api = APIRouter(prefix="/api/instances", tags=["hlss-api"], dependencies=[Depends(require_llss_auth)])


def _get(instance_id: str) -> Instance:
    inst = store.get(instance_id)
    if not inst:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"instance not found: {instance_id}")
    return inst


@api.post("/init", response_model=InitResponse)
async def init(req: InitRequest, bg: BackgroundTasks) -> InitResponse:
    """LLSS created an instance of this HLSS type: remember the callbacks, send the first frame."""
    inst = store.put(Instance(req.instance_id, req.callbacks, req.display))
    bg.add_task(screen.push_all_safe, [inst], force=True, full_refresh=True)
    return InitResponse()


@api.post("/{instance_id}/inputs", response_model=InputResponse)
async def inputs(instance_id: str, ev: InputEvent) -> InputResponse:
    return await screen.handle_input(_get(instance_id), ev)


@api.get("/{instance_id}/status", response_model=InstanceStatus)
async def instance_status(instance_id: str) -> InstanceStatus:
    inst = _get(instance_id)
    return InstanceStatus(instance_id=instance_id, ready=screen.online, active_screen=inst.screen)


@api.delete("/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(instance_id: str) -> Response:
    if not store.delete(instance_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "instance not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@api.post("/{instance_id}/render", status_code=status.HTTP_202_ACCEPTED)
async def render(instance_id: str, bg: BackgroundTasks) -> dict:
    bg.add_task(screen.push_all_safe, [_get(instance_id)], force=True)
    return {"status": "scheduled"}


@api.get("/{instance_id}/frame", response_model=FrameMetadata)
async def frame(instance_id: str) -> FrameMetadata:
    inst = _get(instance_id)
    return FrameMetadata(instance_id=instance_id, has_frame=inst.frame_id is not None,
                         frame_id=inst.frame_id, frame_hash=inst.frame_hash, screen_type=inst.screen,
                         width=800, height=480, created_at=inst.frame_at)


@api.post("/{instance_id}/frame/send", response_model=FrameSendResponse)
async def frame_send(instance_id: str) -> FrameSendResponse:
    fid = await screen.push(_get(instance_id), force=True)
    return FrameSendResponse(status="sent" if fid else "no_frame", frame_id=fid)


app.include_router(api)


@app.get("/health", response_model=Health, tags=["health"])
async def health() -> Health:
    return Health(status="ok", version=__version__,
                  home_assistant="connected" if screen.online else "disconnected",
                  instances=len(store.all()))


@app.get("/preview.png", tags=["debug"])
async def preview(scale: int = 1, room: str = home.HOME) -> Response:
    """What the screen shows right now (internal network only; no LLSS involved). ?room=sala etc.,
    ?room=saver for the idle screen."""
    if room not in (home.HOME, home.SAVER) and room not in home.ROOMS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"rooms: {', '.join(home.ROOMS)}, saver")
    img = await asyncio.to_thread(render_view, screen.view(), room)
    if scale > 1:
        k = min(scale, 4)
        img = img.resize((img.width * k, img.height * k), Image.NEAREST)
    buf = io.BytesIO()
    img.convert("1").save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")
