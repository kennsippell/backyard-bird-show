from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    site_name: str
    display_address: str
    timezone: ZoneInfo
    detector_url: str
    detector_username: str
    detector_password: str
    page_size: int
    image_model: str
    image_api_key: str
    max_generations_per_month: int
    output_dir: Path
    cache_dir: Path
    state_db: Path
    min_confidence: float = 0.75
    window_days: int = 14


def _required(section: dict, key: str, section_name: str) -> str:
    value = section.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"Missing required setting [{section_name}].{key}")
    return value.strip()


def load_config(path: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ConfigurationError(f"Could not read config file {path}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigurationError(f"Invalid TOML in {path}: {error}") from error

    site = raw.get("site", {})
    detector = raw.get("birdnet_go", {})
    images = raw.get("images", {})
    paths = raw.get("paths", {})

    try:
        timezone = ZoneInfo(_required(site, "timezone", "site"))
    except ZoneInfoNotFoundError as error:
        raise ConfigurationError(f"Unknown IANA timezone: {site.get('timezone')!r}") from error

    detector_url = _required(detector, "base_url", "birdnet_go").rstrip("/")
    if not detector_url.startswith(("http://", "https://")):
        raise ConfigurationError("[birdnet_go].base_url must start with http:// or https://")

    page_size = detector.get("page_size", 1000)
    if not isinstance(page_size, int) or not 1 <= page_size <= 1000:
        raise ConfigurationError("[birdnet_go].page_size must be between 1 and 1000")

    max_generations = images.get("max_generations_per_month", 20)
    if not isinstance(max_generations, int) or max_generations < 0:
        raise ConfigurationError("[images].max_generations_per_month must be 0 or greater")

    provider = images.get("provider", "google-gemini")
    if provider != "google-gemini":
        raise ConfigurationError("Only the google-gemini image provider is currently supported")

    api_key_env = _required(images, "api_key_env", "images")
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        api_key = ""

    password_env = detector.get("password_env", "")
    if not isinstance(password_env, str):
        raise ConfigurationError("[birdnet_go].password_env must be a string")
    password = os.environ.get(password_env, "") if password_env else ""

    return Config(
        site_name=_required(site, "name", "site"),
        display_address=_required(site, "display_address", "site"),
        timezone=timezone,
        detector_url=detector_url,
        detector_username=detector.get("username", "birdnet-client"),
        detector_password=password,
        page_size=page_size,
        image_model=images.get("model", "gemini-3.1-flash-image"),
        image_api_key=api_key,
        max_generations_per_month=max_generations,
        output_dir=Path(_required(paths, "output_dir", "paths")),
        cache_dir=Path(_required(paths, "cache_dir", "paths")),
        state_db=Path(_required(paths, "state_db", "paths")),
    )
