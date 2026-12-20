# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`bird-cards` is a nightly one-shot job that runs on a Raspberry Pi next to BirdNET-Go. It pulls the 14 complete local calendar days before the run (the window ends yesterday, so the 00:05 run never shows a near-empty today) of detections from BirdNET-Go's HTTP API, keeps those at confidence ≥ 0.75, and renders one 1920×1080 PNG "card" per species (or a single quiet-backyard card if none) into a folder that a photo frame (Fotoo) reads over a read-only Samba share (`bird-cards`, user `birdframe`, set up by `deploy/setup-pi.sh` via `/etc/samba/bird-cards.conf`). Species portraits and ID cues are generated once via Google Gemini and cached forever.

Deployment: one copy per site (Winnipeg and Kenora Pis), each with its own `/etc/bird-cards/site.toml` (installed by `deploy/push-to-pi.sh` from local `config.toml` or `--config FILE`, with `[paths]` rewritten to `/srv/bird-cards`), run by `deploy/bird-cards.timer` at 00:05 local time. See README.md for Pi install steps.

## Commands

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
pytest                                   # all tests
pytest tests/test_service.py::test_cached_portrait_is_reused_on_next_update   # single test
bird-cards --config config.toml          # run locally (config.toml is gitignored; copy from config.example.toml)
```

The site timezone lives only in the config's `[site].timezone`: `setup-pi.sh` reads it via `load_config` and sets the system timezone and BirdNET-Go's `TZ` (`BIRDNET_TZ`) from it. Don't hardcode a timezone in the scripts.

`launch-local-birdnet.sh` sets up BirdNET-Go itself via Docker (bound to 127.0.0.1:8080 unless `BIRDNET_BIND_ADDR` is set; `deploy/setup-pi.sh` sets 0.0.0.0 so it is reachable on the LAN); it is not part of the Python package.

## Architecture

Pipeline in `src/bird_cards/service.py::update_cards`, everything else is a component it wires together:

1. `config.py` — loads TOML into a frozen `Config`. Secrets (Gemini key, BirdNET-Go password) come from env vars named in the TOML (`api_key_env`, `password_env`), never the TOML itself. `min_confidence` and `window_days` are dataclass defaults, not TOML settings. Only the `google-gemini` provider is accepted.
2. `detections.py` — `BirdNetGoClient` uses stdlib `urllib` only. Paginates `/api/v2/detections`, tolerates both list and `{data, total}` response shapes, and on 401 logs in via `/api/v2/auth/login` + redirect (cookie jar) and retries.
3. `service._aggregate` — filters by local date (converted to site timezone) and confidence, groups by slug of scientific name.
4. `generator.py` — `GoogleImageGenerator` calls `client.interactions.create` and returns image bytes + text cues. Prompts must not include address, site name, or detection data (privacy promise in README). It is constructed lazily, so runs where everything is cached need no API key. Requests time out after `REQUEST_TIMEOUT_SECONDS`. HTTP 5xx (e.g. 503 "high demand") is retried after `SERVER_ERROR_RETRY_DELAYS_SECONDS`; 429 is never retried, and SDK-level retries are disabled. There is deliberately no local spending cap: cost control is left to Google's rate limits and the account's billing budget.
5. `render.py` — Pillow rendering styled after `card-design.png`. Uses the bundled Libre Baskerville variable fonts in `src/bird_cards/fonts/` (OFL, shipped as package data), not system fonts; `_font` picks the file and sets weight 400 or 600 (SemiBold). Portraits/scenes are multiplied onto the paper after `_whiten_background` so the generated paper colour disappears. Cue text is parsed by `_cue_lines` (drops intro lines and list markers) and shown as one paragraph.

Cache layout under `cache_dir`: `portraits/<slug>.png`, `metadata/<slug>.json` (cues + model), `scenes/quiet-backyard.png`. Both portrait and metadata must exist to count as cached. Portrait requests pass `response_modalities=["text", "image"]` (without it the model may return the image only), which requires `api_version="v1beta"` per request (`INTERACTIONS_API_VERSION`; the SDK default `v1` rejects it with HTTP 400); if cues still come back empty, `generate_cues` makes a cheap text-only request. A cached entry with empty cues gets cues-only regenerated on the next run, keeping its portrait.

Output is atomic: cards render into a temp staging dir inside `output_dir`, then `_commit_cards` moves them in and deletes stale `bird-*.png` / `quiet-backyard.png`. Cached portraits are never pruned. Output file naming (`bird-<slug>.png`, `quiet-backyard.png`, `collage.png`) is relied on by the pruning logic.

`render.render_collage` builds `collage.png` (written when ≥2 species qualify) purely from the species' cached portraits: it must never trigger image generation. Species are ordered by days heard; `_collage_grid` sizes the grid, and if cells would fall below `COLLAGE_MIN_CELL` the least-heard species are dropped and summarised as "+ N more".

## Testing

Tests in `tests/test_service.py` inject `FakeDetector` / `FakeGenerator` through `update_cards(config, now=..., detector=..., generator=...)` and monkeypatch `BirdNetGoClient._request` for API parsing — no network or API key needed. Use the same injection points for new tests.
