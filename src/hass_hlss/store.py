"""Registered LLSS instances, persisted as one small JSON file (no database needed)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from hass_hlss.schemas import Callbacks, Display


@dataclass
class Instance:
    instance_id: str
    callbacks: Callbacks
    display: Display
    # last frame accepted by LLSS (not persisted: a restart re-renders and re-submits)
    frame_id: str | None = field(default=None, compare=False)
    frame_hash: str | None = field(default=None, compare=False)
    frame_at: str | None = field(default=None, compare=False)
    # screen shown (home or a home.ROOMS id) and when it was opened (monotonic); a restart goes home
    screen: str = field(default="home", compare=False)
    screen_at: float = field(default=0.0, compare=False)
    # last key press (monotonic): the idle screen comes SAVER_IDLE_MIN after it
    key_at: float = field(default_factory=time.monotonic, compare=False)


class Store:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "instances.json"
        self.items: dict[str, Instance] = {}
        if self.path.exists():
            for d in json.loads(self.path.read_text(encoding="utf-8")):
                self.items[d["instance_id"]] = Instance(
                    d["instance_id"], Callbacks(**d["callbacks"]), Display(**d["display"]))

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = [{"instance_id": i.instance_id, "callbacks": i.callbacks.model_dump(),
                 "display": i.display.model_dump()} for i in self.items.values()]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def put(self, inst: Instance) -> Instance:
        old = self.items.get(inst.instance_id)
        if old:  # re-init: keep what we know about its last frame
            inst.frame_id, inst.frame_hash, inst.frame_at = old.frame_id, old.frame_hash, old.frame_at
            inst.screen, inst.screen_at, inst.key_at = old.screen, old.screen_at, old.key_at
        self.items[inst.instance_id] = inst
        self._save()
        return inst

    def get(self, instance_id: str) -> Instance | None:
        return self.items.get(instance_id)

    def delete(self, instance_id: str) -> bool:
        if self.items.pop(instance_id, None) is None:
            return False
        self._save()
        return True

    def all(self) -> list[Instance]:
        return list(self.items.values())
