from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from bird_cards.config import Config
from bird_cards.detections import BirdNetGoClient, Detection
from bird_cards.generator import GeneratedPortrait, GenerationError, GoogleImageGenerator
from bird_cards.render import SpeciesCard, render_collage, render_quiet_card, render_species_card

COLLAGE_NAME = "collage.png"

log = logging.getLogger(__name__)


def _slug(scientific_name: str) -> str:
    plain = unicodedata.normalize("NFKD", scientific_name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", plain).strip("_").lower()
    if not slug:
        raise ValueError(f"Cannot create a cache key for {scientific_name!r}")
    return slug


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _save_portrait(image_bytes: bytes, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp.png")
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            source.convert("RGBA").save(temp, format="PNG", optimize=True)
    except (OSError, ValueError) as error:
        temp.unlink(missing_ok=True)
        raise RuntimeError(f"Generated portrait is not a valid image: {error}") from error
    temp.replace(path)


def _cues_from_file(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    cues = data.get("identification_cues")
    if not isinstance(cues, str):
        raise RuntimeError(f"Cached cue file is invalid: {path}")
    return cues


def _generate_cached(
    cache_dir: Path,
    key: str,
    generator_factory: Callable[[], GoogleImageGenerator],
    common_name: str,
    scientific_name: str,
) -> tuple[Path, str]:
    portrait = cache_dir / "portraits" / f"{key}.png"
    metadata = cache_dir / "metadata" / f"{key}.json"
    if portrait.is_file() and metadata.is_file():
        cues = _cues_from_file(metadata)
        if cues.strip():
            return portrait, cues
        # Portrait cached without cues (the model skipped the text): fetch just
        # the cues, which is cheap, and keep the portrait.
        try:
            cues = generator_factory().generate_cues(common_name, scientific_name)
        except GenerationError as error:
            log.warning("Still no identification cues for %s: %s", common_name, error)
            return portrait, ""
        data = json.loads(metadata.read_text(encoding="utf-8"))
        _atomic_json(metadata, {**data, "identification_cues": cues})
        return portrait, cues

    generator = generator_factory()
    result: GeneratedPortrait = generator.generate_portrait(common_name, scientific_name)
    _save_portrait(result.image_bytes, portrait)
    _atomic_json(
        metadata,
        {
            "common_name": common_name,
            "scientific_name": scientific_name,
            "identification_cues": result.identification_cues,
            "model": generator.model_name,
        },
    )
    return portrait, result.identification_cues


def _generate_quiet_scene(
    cache_dir: Path,
    generator_factory: Callable[[], GoogleImageGenerator],
) -> Path:
    path = cache_dir / "scenes" / "quiet-backyard.png"
    if path.is_file():
        return path
    generator = generator_factory()
    result = generator.generate_quiet_scene()
    _save_portrait(result.image_bytes, path)
    return path


def _aggregate(
    detections: list[Detection],
    min_confidence: float,
    start: date,
    end: date,
    timezone: ZoneInfo,
) -> dict[str, dict]:
    grouped: dict[str, dict] = {}
    for detection in detections:
        local_time = detection.detected_at.astimezone(timezone)
        if not start <= local_time.date() <= end or detection.confidence < min_confidence:
            continue
        key = _slug(detection.scientific_name)
        item = grouped.setdefault(
            key,
            {
                "scientific_name": detection.scientific_name,
                "common_name": detection.common_name or detection.scientific_name,
                "calls": 0,
                "last_heard": local_time,
                "daily_counts": defaultdict(int),
            },
        )
        item["calls"] += 1
        item["daily_counts"][local_time.date()] += 1
        if local_time > item["last_heard"]:
            item["last_heard"] = local_time
    return grouped


def _commit_cards(staging: Path, output_dir: Path) -> None:
    new_names = {path.name for path in staging.glob("*.png")}
    for path in staging.glob("*.png"):
        path.replace(output_dir / path.name)
    for path in output_dir.glob("bird-*.png"):
        if path.name not in new_names:
            path.unlink()
    for name in ("quiet-backyard.png", COLLAGE_NAME):
        if name not in new_names:
            (output_dir / name).unlink(missing_ok=True)


def update_cards(
    config: Config,
    *,
    now: datetime | None = None,
    detector: BirdNetGoClient | None = None,
    generator: GoogleImageGenerator | None = None,
) -> list[Path]:
    local_now = (now or datetime.now(config.timezone)).astimezone(config.timezone)
    # Complete days only: the window ends yesterday. Including today would leave
    # the last day nearly empty, since the job runs just after midnight.
    end = local_now.date() - timedelta(days=1)
    start = end - timedelta(days=config.window_days - 1)
    days = [start + timedelta(days=offset) for offset in range(config.window_days)]

    detector = detector or BirdNetGoClient(
        config.detector_url,
        config.timezone,
        page_size=config.page_size,
        username=config.detector_username,
        password=config.detector_password,
    )
    detections = detector.list_detections(start, end)
    species = _aggregate(detections, config.min_confidence, start, end, config.timezone)

    generator_instance = generator

    def get_generator() -> GoogleImageGenerator:
        nonlocal generator_instance
        if generator_instance is None:
            generator_instance = GoogleImageGenerator(config.image_api_key, config.image_model)
        return generator_instance

    config.output_dir.mkdir(parents=True, exist_ok=True)
    config.cache_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".bird-cards-", dir=config.output_dir))
    try:
        if not species:
            scene = _generate_quiet_scene(config.cache_dir, get_generator)
            render_quiet_card(
                scene,
                staging / "quiet-backyard.png",
                config.site_name,
                config.display_address,
            )
        else:
            species_cards: list[SpeciesCard] = []
            for key, item in sorted(species.items(), key=lambda pair: pair[1]["common_name"].casefold()):
                portrait, cues = _generate_cached(
                    config.cache_dir,
                    key,
                    get_generator,
                    item["common_name"],
                    item["scientific_name"],
                )
                card = SpeciesCard(
                    common_name=item["common_name"],
                    scientific_name=item["scientific_name"],
                    portrait_path=portrait,
                    cues=cues,
                    last_heard=item["last_heard"],
                    calls=item["calls"],
                    daily_counts=dict(item["daily_counts"]),
                )
                species_cards.append(card)
                render_species_card(
                    card,
                    staging / f"bird-{key}.png",
                    config.site_name,
                    config.display_address,
                    config.timezone,
                    days,
                    local_now.date(),
                )
            # Built only from the portraits above: no extra image generation.
            if len(species_cards) >= 2:
                render_collage(species_cards, staging / COLLAGE_NAME, config.site_name, config.display_address, days)
        _commit_cards(staging, config.output_dir)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    cards = list(config.output_dir.glob("bird-*.png"))
    for name in ("quiet-backyard.png", COLLAGE_NAME):
        if (config.output_dir / name).is_file():
            cards.append(config.output_dir / name)
    return sorted(cards)
