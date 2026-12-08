from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

from google.genai.errors import APIError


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
        except ImportError as error:
            raise GenerationError(
                "google-genai is not installed; install the project dependencies"
            ) from error
        self._client = genai.Client(api_key=api_key)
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
            "identification cues as response text, not painted into the image."
        )
        return self._generate(prompt)

    def generate_quiet_scene(self) -> GeneratedPortrait:
        prompt = (
            "Create one 16:9 vintage watercolor painting of a quiet Canadian backyard "
            "at early morning: garden, trees, a simple bird feeder, calm natural light, "
            "and no visible birds. No lettering, labels, frame, or signature."
        )
        return self._generate(prompt)

    def _generate(self, prompt: str) -> GeneratedPortrait:
        try:
            interaction = self._client.interactions.create(model=self._model, input=prompt)
        except APIError as error:
            raise GenerationError(f"Google image generation failed: {error}") from error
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
        text = getattr(interaction, "output_text", "") or ""
        return GeneratedPortrait(image_bytes=image_bytes, identification_cues=str(text).strip())
