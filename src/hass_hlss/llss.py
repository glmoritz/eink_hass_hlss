"""Callbacks into LLSS: frame upload and state-change notify (URLs come from /instances/init)."""

from __future__ import annotations

import httpx

from hass_hlss.config import get_settings
from hass_hlss.security import create_llss_token
from hass_hlss.store import Instance


def callback_url(inst: Instance, kind: str) -> str:
    """kind: frames | notify. LLSS_BASE_URL (e.g. http://eink-llss.tutu.lan) wins over the init callbacks."""
    base = get_settings().llss_base_url.rstrip("/")
    if not base:
        return getattr(inst.callbacks, kind)
    if not base.endswith("/api"):
        base += "/api"
    return f"{base}/instances/{inst.instance_id}/{kind}"


def _auth(inst: Instance) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_llss_token('instance_access', inst.instance_id)}"}


async def submit_frame(inst: Instance, png: bytes, *, top_pressed: bytes | None = None,
                       bottom_pressed: bytes | None = None, top_enabled_mask: int | None = None,
                       bottom_enabled_mask: int | None = None, full_refresh: bool = False) -> str | None:
    """POST the whole frame (multipart `file`, plus optional pressed strips/masks). Returns LLSS's frame_id."""
    files = [("file", ("frame.png", png, "image/png"))]
    if top_pressed:
        files.append(("top_pressed", ("top_pressed.png", top_pressed, "image/png")))
    if bottom_pressed:
        files.append(("bottom_pressed", ("bottom_pressed.png", bottom_pressed, "image/png")))
    data: dict[str, str] = {}
    if top_enabled_mask is not None:
        data["top_enabled_mask"] = str(top_enabled_mask & 0xFF)
    if bottom_enabled_mask is not None:
        data["bottom_enabled_mask"] = str(bottom_enabled_mask & 0xFF)
    if full_refresh:
        data["full_refresh"] = "1"
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(callback_url(inst, "frames"), headers=_auth(inst), files=files, data=data or None)
        r.raise_for_status()
        return r.json().get("frame_id")


async def notify(inst: Instance) -> bool:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(callback_url(inst, "notify"), headers=_auth(inst))
        return r.status_code == 202
