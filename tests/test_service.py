from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from bird_cards.config import Config
from bird_cards.detections import BirdNetGoClient, Detection
from bird_cards.generator import GeneratedPortrait
from bird_cards.render import SpeciesCard, render_species_card
from bird_cards.service import _aggregate, update_cards


class FakeDetector:
    def __init__(self, rows: list[Detection]) -> None:
        self.rows = rows
        self.requested: tuple[date, date] | None = None

    def list_detections(self, start: date, end: date) -> list[Detection]:
        self.requested = (start, end)
        return self.rows


class FakeGenerator:
    model_name = "fake-model"

    def __init__(self) -> None:
        self.portrait_calls = 0
        self.scene_calls = 0
        self.cue_calls = 0

    @staticmethod
    def _image() -> bytes:
        import io

        image = Image.new("RGB", (64, 64), "#8ca77c")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def generate_portrait(self, common_name: str, scientific_name: str) -> GeneratedPortrait:
        self.portrait_calls += 1
        return GeneratedPortrait(self._image(), "Brown cap; clear whistled song; short bill.")

    def generate_cues(self, common_name: str, scientific_name: str) -> str:
        self.cue_calls += 1
        return "Bold white head; huge yellow bill; dark body."

    def generate_quiet_scene(self) -> GeneratedPortrait:
        self.scene_calls += 1
        return GeneratedPortrait(self._image(), "")


def config_at(tmp_path: Path) -> Config:
    return Config(
        site_name="Winnipeg",
        display_address="Backyard",
        timezone=ZoneInfo("America/Winnipeg"),
        detector_url="http://birdnet.local:8080",
        detector_username="birdnet-client",
        detector_password="",
        page_size=1000,
        image_model="fake-model",
        image_api_key="not-used",
        output_dir=tmp_path / "output",
        cache_dir=tmp_path / "cache",
    )


def test_aggregation_applies_threshold_and_14_day_window() -> None:
    tz = ZoneInfo("America/Winnipeg")
    start = date(2026, 12, 1)
    rows = [
        Detection("Turdus migratorius", "American Robin", datetime(2026, 12, 1, 8, tzinfo=tz), 0.75),
        Detection("Turdus migratorius", "American Robin", datetime(2026, 12, 2, 8, tzinfo=tz), 0.74),
        Detection("Turdus migratorius", "American Robin", datetime(2026, 11, 30, 8, tzinfo=tz), 0.99),
    ]

    result = _aggregate(rows, 0.75, start, date(2026, 12, 14), tz)

    robin = result["turdus_migratorius"]
    assert robin["calls"] == 1
    assert robin["daily_counts"] == {date(2026, 12, 1): 1}


def test_card_creation_caches_portrait_and_prunes_expired_cards(tmp_path: Path) -> None:
    config = config_at(tmp_path)
    tz = config.timezone
    generator = FakeGenerator()
    detector = FakeDetector(
        [
            Detection(
                "Turdus migratorius",
                "American Robin",
                datetime(2026, 12, 6, 8, tzinfo=tz),
                0.9,
            )
        ]
    )
    now = datetime(2026, 12, 7, 0, 5, tzinfo=tz)

    update_cards(config, now=now, detector=detector, generator=generator)
    assert (config.output_dir / "bird-turdus_migratorius.png").is_file()
    assert generator.portrait_calls == 1

    detector.rows = []
    update_cards(config, now=now, detector=detector, generator=generator)
    assert not list(config.output_dir.glob("bird-*.png"))
    assert (config.output_dir / "quiet-backyard.png").is_file()
    with Image.open(config.output_dir / "quiet-backyard.png") as card:
        assert card.size == (1920, 1080)
    assert generator.portrait_calls == 1
    assert generator.scene_calls == 1


def test_cached_portrait_is_reused_on_next_update(tmp_path: Path) -> None:
    config = replace(config_at(tmp_path), image_api_key="")
    tz = config.timezone
    row = Detection(
        "Turdus migratorius",
        "American Robin",
        datetime(2026, 12, 6, 8, tzinfo=tz),
        0.9,
    )
    detector = FakeDetector([row])
    generator = FakeGenerator()
    now = datetime(2026, 12, 7, 0, 5, tzinfo=tz)

    update_cards(config, now=now, detector=detector, generator=generator)
    update_cards(config, now=now, detector=detector)

    assert generator.portrait_calls == 1


def test_birdnet_go_client_reads_paginated_api_rows() -> None:
    client = BirdNetGoClient(
        "http://birdnet.local:8080",
        ZoneInfo("America/Winnipeg"),
        page_size=2,
    )
    pages = [
        {
            "data": [
                {
                    "scientificName": "Turdus migratorius",
                    "commonName": "American Robin",
                    "timestamp": "2026-12-01T08:00:00-06:00",
                    "confidence": 0.9,
                },
                {
                    "scientificName": "Poecile atricapillus",
                    "commonName": "Black-capped Chickadee",
                    "timestamp": "2026-12-01T09:00:00-06:00",
                    "confidence": 0.8,
                },
            ],
            "total": 3,
        },
        {
            "data": [
                {
                    "scientificName": "Sturnus vulgaris",
                    "commonName": "European Starling",
                    "timestamp": "2026-12-02T10:00:00-06:00",
                    "confidence": 0.76,
                }
            ],
            "total": 3,
        },
    ]
    requested_urls: list[str] = []

    def fake_request(url: str, data: bytes | None = None) -> tuple[int, bytes]:
        requested_urls.append(url)
        return 200, json.dumps(pages[len(requested_urls) - 1]).encode()

    client._request = fake_request  # type: ignore[method-assign]
    detections = client.list_detections(date(2026, 12, 1), date(2026, 12, 14))

    assert len(detections) == 3
    assert detections[-1].confidence == 0.76
    assert "offset=2" in requested_urls[1]


def test_species_card_is_1920_by_1080(tmp_path: Path) -> None:
    portrait = tmp_path / "portrait.png"
    Image.new("RGBA", (80, 80), "#aabbcc").save(portrait)
    output = tmp_path / "card.png"
    day = date(2026, 12, 7)
    tz = ZoneInfo("America/Winnipeg")

    render_species_card(
        SpeciesCard(
            common_name="American Robin",
            scientific_name="Turdus migratorius",
            portrait_path=portrait,
            cues="Orange breast; upright posture; clear whistled song.",
            last_heard=datetime(2026, 12, 7, 8, tzinfo=tz),
            calls=4,
            daily_counts={day: 4},
        ),
        output,
        "Winnipeg",
        "Backyard",
        tz,
        [day - timedelta(days=i) for i in reversed(range(14))],
    )

    with Image.open(output) as card:
        assert card.size == (1920, 1080)


def test_cue_lines_drop_intro_and_numbering() -> None:
    from bird_cards.render import _cue_lines

    text = "Here are three cues for the bird:\n\n1.  Black cap.\n2) Buff flanks.\n- Long tail."
    assert _cue_lines(text) == ["Black cap.", "Buff flanks.", "Long tail."]


def test_long_species_name_is_never_truncated(tmp_path: Path) -> None:
    from PIL import ImageDraw

    from bird_cards.render import COLUMN_LEFT, COLUMN_RIGHT, _fit_name

    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    for name in ("BLACK-CAPPED CHICKADEE", "NORTHERN ROUGH-WINGED SWALLOW", "EURASIAN COLLARED-DOVE"):
        _, lines = _fit_name(draw, name, COLUMN_RIGHT - COLUMN_LEFT)
        assert " ".join(lines) == name


def test_cached_portrait_without_cues_gets_cues_only(tmp_path: Path) -> None:
    import json

    config = config_at(tmp_path)
    tz = config.timezone
    row = Detection("Haliaeetus leucocephalus", "Bald Eagle", datetime(2026, 12, 6, 8, tzinfo=tz), 0.9)
    detector = FakeDetector([row])
    now = datetime(2026, 12, 7, 0, 5, tzinfo=tz)
    update_cards(config, now=now, detector=detector, generator=FakeGenerator())
    metadata = config.cache_dir / "metadata" / "haliaeetus_leucocephalus.json"
    portrait = config.cache_dir / "portraits" / "haliaeetus_leucocephalus.png"
    data = json.loads(metadata.read_text())
    metadata.write_text(json.dumps({**data, "identification_cues": ""}))
    portrait_bytes = portrait.read_bytes()

    generator = FakeGenerator()
    update_cards(config, now=now, detector=detector, generator=generator)

    assert generator.portrait_calls == 0
    assert generator.cue_calls == 1
    assert portrait.read_bytes() == portrait_bytes
    assert json.loads(metadata.read_text())["identification_cues"].startswith("Bold white head")


def test_collage_uses_cached_portraits_and_follows_species_count(tmp_path: Path) -> None:
    config = config_at(tmp_path)
    tz = config.timezone
    now = datetime(2026, 12, 7, 0, 5, tzinfo=tz)
    eagle = Detection("Haliaeetus leucocephalus", "Bald Eagle", datetime(2026, 12, 6, 8, tzinfo=tz), 0.9)
    chickadee = Detection("Poecile atricapillus", "Black-capped Chickadee", datetime(2026, 12, 5, 8, tzinfo=tz), 0.9)
    collage = config.output_dir / "collage.png"

    generator = FakeGenerator()
    update_cards(config, now=now, detector=FakeDetector([eagle, chickadee]), generator=generator)
    assert collage.is_file()
    with Image.open(collage) as image:
        assert image.size == (1920, 1080)
    assert generator.portrait_calls == 2  # one per species card; none for the collage
    assert generator.scene_calls == 0

    # A single species: its own card is enough, so the stale collage is pruned.
    update_cards(config, now=now, detector=FakeDetector([eagle]), generator=generator)
    assert not collage.exists()


def test_collage_with_many_species_stays_within_card(tmp_path: Path) -> None:
    from bird_cards.render import COLLAGE_LABEL_RATIO, COLLAGE_MIN_CELL, _collage_grid

    for count in (2, 3, 7, 12, 25, 60):
        columns, rows, cell = _collage_grid(count)
        assert columns * rows >= count
        assert columns * cell <= 1920 and rows * cell * (1 + COLLAGE_LABEL_RATIO) <= 1080
    # Enough species to trigger the "+ N more" cap still renders.
    from bird_cards.render import SpeciesCard, render_collage

    portrait = tmp_path / "portrait.png"
    Image.new("RGB", (64, 64), "#8ca77c").save(portrait)
    tz = ZoneInfo("America/Winnipeg")
    days = [date(2026, 11, 24) + timedelta(days=i) for i in range(14)]
    cards = [
        SpeciesCard(f"Test Bird {i}", f"Genus species{i}", portrait, "", datetime(2026, 12, 6, 8, tzinfo=tz), 1, {days[i % 14]: 1})
        for i in range(60)
    ]
    render_collage(cards, tmp_path / "collage.png", "Winnipeg", "Backyard", days)
    with Image.open(tmp_path / "collage.png") as image:
        assert image.size == (1920, 1080)
    assert _collage_grid(60)[2] < COLLAGE_MIN_CELL  # i.e. the cap really was exercised


def test_window_is_the_last_14_complete_days(tmp_path: Path) -> None:
    config = config_at(tmp_path)
    tz = config.timezone
    now = datetime(2026, 12, 7, 0, 5, tzinfo=tz)
    today = Detection("Turdus migratorius", "American Robin", datetime(2026, 12, 7, 0, 1, tzinfo=tz), 0.9)
    yesterday = Detection("Corvus corax", "Common Raven", datetime(2026, 12, 6, 23, 50, tzinfo=tz), 0.9)
    detector = FakeDetector([today, yesterday])

    update_cards(config, now=now, detector=detector, generator=FakeGenerator())

    assert detector.requested == (date(2026, 11, 23), date(2026, 12, 6))
    assert (config.output_dir / "bird-corvus_corax.png").is_file()
    assert not (config.output_dir / "bird-turdus_migratorius.png").exists()
