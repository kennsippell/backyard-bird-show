# Backyard Bird Cards

A local companion for BirdNET-Go. Each night it reads the previous 14 local
calendar days of detections, keeps detections at confidence **0.75 or higher**,
and writes one 1920×1080 PNG card per qualifying species. If there are no
qualifying species, it writes a quiet-backyard card. When two or more species
qualify, it also writes `collage.png`, a single card showing all of them, made
from the already-cached portraits (no extra image generation). Expired cards are pruned;
cached portraits are kept.

The renderer uses Pillow. New watercolor portraits and identification cues are
requested from Google's Gemini image-generation API once per species and cached
on the Pi. Requests contain species names and generic art instructions, not the
address, site name, timestamps, or detection history. Field cues are
AI-generated and should be checked against a reliable field guide.

This project does not include BirdNET-Go or Fugleramme code or artwork. BirdNET-Go
is a separate dependency; its upstream repository currently lists CC BY-NC-SA 4.0.

## Pi layout

Run one copy per site, with a different `/etc/bird-cards/site.toml` on the
Winnipeg and Kenora Pis. The site's timezone is set only in its config
(`[site].timezone`); setup applies it to the Pi and to BirdNET-Go. The card program only writes
the image folder; `setup-pi.sh` shares it read-only over SMB for Fotoo (see below).

The Gemini API key and optional BirdNET-Go password are read from environment
variables, not the TOML file. Create `/etc/bird-cards/secrets.env` with mode
`0600`, for example:

```sh
GEMINI_API_KEY=replace-with-your-key
# Only needed if BirdNET-Go's private mode is enabled:
BIRDNET_GO_PASSWORD=replace-with-detector-password
```

Copy `config.example.toml` to `config.toml` on this computer and set the site's
name, display address, timezone and detector URL; `deploy/push-to-pi.sh` installs
it as `/etc/bird-cards/site.toml` with `[paths]` pointed at `/srv/bird-cards`.
Keep the two sites' configs in separate files (pass `--config FILE`).

## Install

### Scripted

From this computer, once you can SSH into the Pi:

```sh
deploy/push-to-pi.sh birds@bird-saver.local      # add --skip-birdnet to leave out BirdNET-Go
deploy/push-to-pi.sh birds@kenora.local --config kenora.toml   # another site's config
```

This copies the project (only git-tracked/unignored files, so no local secrets
or caches) plus the site config (`config.toml` unless `--config` is given) to
`~/bird-cards` on the Pi and runs `deploy/setup-pi.sh` there with sudo. The
setup script installs the config as `/etc/bird-cards/site.toml` (overwriting
the Pi's copy, with `[paths]` set to `/srv/bird-cards`), sets the Pi's and
BirdNET-Go's timezone from it, creates the `birdcards` user, folders, venv and
systemd timer, prompts for the Gemini
key, and installs Docker and BirdNET-Go via `launch-local-birdnet.sh` if a
microphone is attached. BirdNET-Go's web UI is published on the LAN at
`http://<hostname>.local:8080` (set `BIRDNET_BIND_ADDR=127.0.0.1` when running
`setup-pi.sh` directly to keep it Pi-only); turn on its login settings, since
anyone on the network can otherwise change them. It is safe to re-run to deploy
code updates.

It also shares the cards folder read-only over SMB (Samba) as
`smb://<hostname>.local/bird-cards`, readable only by the `birdframe` user. On
first install it asks for that user's password (or set it later with
`sudo smbpasswd -a birdframe`). In Fotoo, add a local network (SMB) source with
that server, share, user and password. The job's temporary `.bird-cards-*`
staging folder is hidden from the share.

### Deployment scripts

Scripts marked "this computer" take an optional `[user@host]`, defaulting to
`birds@bird-saver.local`.

| Script | Runs on | What it does |
|---|---|---|
| `deploy/push-to-pi.sh` | this computer | Copies the project and `config.toml` (or `--config FILE`) to the Pi and runs `setup-pi.sh` there, for first install, code updates and config changes. |
| `deploy/run-on-pi.sh` | this computer | Runs the nightly card job on the Pi now, following its log and reporting success or failure. |
| `deploy/view-cards-on-pi.sh` | this computer | Copies the Pi's current cards to `~/bird-cards-preview` (or a given folder) and opens it. |
| `launch-local-birdnet.sh` | the Pi or this computer | Sets up and starts BirdNET-Go in Docker, bound to `127.0.0.1` unless `BIRDNET_BIND_ADDR` is set, in the timezone `BIRDNET_TZ` (default: this machine's). |
| `deploy/setup-pi.sh` | the Pi (sudo) | Installs or updates bird-cards, its nightly timer and BirdNET-Go, keeping secrets and cache; installs the site config given with `--config`, otherwise keeps the existing one. |

## Image-generation cost

The app does not limit image generation itself; it relies on Google's rate
limits and on the budget or spending controls you set in your Google account.
Each species is generated once and cached, so cost is roughly one image per new
species (plus one quiet-backyard scene), at the currently documented Gemini 3.1
Flash Image 1K rate of US$0.067 per image. Check [current Gemini API
pricing](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-image)
and set a billing budget/alert before deployment. Image models generally need
a paid (billing-enabled) project; on the free tier requests may fail with HTTP
429.

Gemini's free and paid tiers have different data-use terms. Review Google's
current terms and choose the tier appropriate for you. The prompts omit
location/address and detection records, but do include bird names.

## Development

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest
```
