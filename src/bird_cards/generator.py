from __future__ import annotations

import base64
import binascii
import logging
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class GeneratedPortrait:
    image_bytes: bytes
    identification_cues: str


class GenerationError(RuntimeError):
    pass


class GoogleImageGenerator:
    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise GenerationError(
                "A Google Gemini API key is required to generate uncached portraits"
            )
        try:
            from google import genai
            from google.genai import types
        except ImportError as error:
            raise GenerationError(
                "google-genai is not installed; install the project dependencies"
            ) from error
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=REQUEST_TIMEOUT_SECONDS * 1000,
                # No SDK retries: a 429 means quota/billing, and retries can sleep
                # far past the request timeout on a long Retry-After.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self._model = model

    @property
    def model_name(self) -> str:
        return self._model

    def generate_portrait(self, common_name: str, scientific_name: str) -> GeneratedPortrait:
        prompt = (
            f"Create one square, vintage watercolor natural-history portrait of the "
            f"bird species {common_name} ({scientific_name}). Make the species "
            "recognizable from accurate anatomy and plumage; show one bird, centered "
            "against a quiet warm-paper background. No lettering, labels, frame, "
            "signature, or other species. Also return three concise, accurate field "
            "identification cues as response text, not painted into the image: exactly "
            "three lines, one cue per line, with no introduction, numbering, or bullets."
        )
        result = self._generate(prompt, f"portrait of {common_name}")
        if not result.identification_cues:
            log.warning("Gemini returned no identification cues for %s", common_name)
        return result

    def generate_quiet_scene(self) -> GeneratedPortrait:
        prompt = (
            "Create one 16:9 vintage watercolor painting of a quiet Canadian backyard "
            "at early morning: garden, trees, a simple bird feeder, calm natural light, "
            "and no visible birds. No lettering, labels, frame, or signature."
        )
        return self._generate(prompt, "quiet backyard scene")

    def _generate(self, prompt: str, subject: str) -> GeneratedPortrait:
        log.info("Requesting %s from %s (timeout %ds)", subject, self._model, REQUEST_TIMEOUT_SECONDS)
        started = time.monotonic()
        try:
            interaction = self._client.interactions.create(model=self._model, input=prompt)
        except Exception as error:  # APIError, the SDK's RateLimitError, httpx timeouts
            status = getattr(error, "code", None) or getattr(error, "status_code", None)
            if status == 429:
                raise GenerationError(
                    f"Gemini quota exhausted for {self._model} (HTTP 429): {error}. "
                    "Image models usually need a billing-enabled project."
                ) from error
            raise GenerationError(
                f"Google image generation failed after "
                f"{time.monotonic() - started:.0f}s: {type(error).__name__}: {error}"
            ) from error
        log.info("Received %s after %.1fs", subject, time.monotonic() - started)
        image = getattr(interaction, "output_image", None)
        if image is None or not image.data:
            raise GenerationError("Google returned no generated image")
        try:
            image_bytes = (
                base64.b64decode(image.data, validate=True)
                if isinstance(image.data, str)
                else bytes(image.data)
            )
        except (binascii.Error, TypeError, ValueError) as error:
            raise GenerationError("Google returned malformed image data") from error
        log.debug("Gemini content types: %s", _content_types(interaction))
        return GeneratedPortrait(image_bytes=image_bytes, identification_cues=_all_output_text(interaction))


def _model_output_items(interaction: object) -> list[object]:
    items: list[object] = []
    for step in getattr(interaction, "steps", None) or []:
        if getattr(step, "type", None) == "model_output":
            items.extend(getattr(step, "content", None) or [])
    return items


def _all_output_text(interaction: object) -> str:
    # interaction.output_text only keeps text *after* the last image, which drops
    # cues the model writes before the picture; collect every text part instead.
    parts = [
        item.text
        for item in _model_output_items(interaction)
        if getattr(item, "type", None) == "text" and isinstance(getattr(item, "text", None), str)
    ]
    return "\n".join(part.strip() for part in parts if part.strip())


def _content_types(interaction: object) -> list[str]:
    return [str(getattr(item, "type", "?")) for item in _model_output_items(interaction)]
