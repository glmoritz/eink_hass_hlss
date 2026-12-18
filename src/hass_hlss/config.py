"""Settings from the environment (.env)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)

    app_name: str = "eink-hass-hlss"
    port: int = 8000

    # LLSS <-> HLSS shared key: LLSS signs its calls with it, we sign our callbacks with it.
    hlss_shared_key: str = ""
    llss_token_ttl_seconds: int = 3600
    # Where to reach LLSS. If set, it replaces the host in the callback URLs LLSS sends at init:
    # LLSS builds them from the URL its admin was called on, which may be localhost or a public name.
    llss_base_url: str = ""

    # Home Assistant (websocket API, long-lived access token of a dedicated HA user)
    ha_url: str = "http://homeassistant.tutu.lan:8123"
    ha_token: str = ""

    # Wall clock shown on the screen
    tz: str = "America/Sao_Paulo"
    # Ask the device for a full (flashing) refresh every N minutes to clear e-ink ghosting; 0 = never
    full_refresh_every_min: int = 60
    # A room screen (long press on a light key) goes back home after N idle minutes; 0 = never
    room_timeout_min: int = 5
    # With no key pressed for N minutes, show the idle screen (big clock over the chessboard,
    # render/saver.py); any key wakes it back home. 0 = never
    saver_idle_min: int = 10

    # Registered instances (callbacks, display) survive restarts here
    data_dir: Path = Path("data")


@lru_cache
def get_settings() -> Settings:
    return Settings()
