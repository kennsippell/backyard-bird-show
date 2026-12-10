from __future__ import annotations

import pytest
from google.genai.errors import ClientError

from bird_cards.generator import GenerationError, GoogleImageGenerator


def test_429_fails_immediately_with_quota_message() -> None:
    generator = GoogleImageGenerator("test-key", "gemini-3.1-flash-image")
    calls = 0

    def rate_limited(**kwargs):
        nonlocal calls
        calls += 1
        raise ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})

    generator._client.interactions.create = rate_limited  # type: ignore[method-assign]

    with pytest.raises(GenerationError, match="quota exhausted"):
        generator.generate_portrait("Black-capped Chickadee", "Poecile atricapillus")
    assert calls == 1


def test_cues_are_read_even_when_text_precedes_image() -> None:
    from types import SimpleNamespace as NS

    from bird_cards.generator import _all_output_text

    interaction = NS(steps=[NS(type="model_output", content=[
        NS(type="text", text="Black cap and bib. "),
        NS(type="image", data=b"png"),
        NS(type="text", text=""),
    ])])
    assert _all_output_text(interaction) == "Black cap and bib."
