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


def _server_error(status: int):
    # The class the Interactions API actually raised on the Pi for a 503.
    from types import SimpleNamespace as NS

    from google.genai._interactions_errors import InternalServerError

    return InternalServerError("high demand", response=NS(status_code=status, request=None), body=None)


def test_503_is_retried_then_succeeds(monkeypatch) -> None:
    from types import SimpleNamespace as NS

    from bird_cards import generator as generator_module

    sleeps: list[float] = []
    monkeypatch.setattr(generator_module.time, "sleep", sleeps.append)
    generator = GoogleImageGenerator("test-key", "gemini-3.1-flash-image")
    calls = 0

    def flaky(**kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise _server_error(503)
        return NS(output_image=NS(data=b"png"), steps=[NS(type="model_output", content=[NS(type="text", text="White head.")])])

    generator._client.interactions.create = flaky  # type: ignore[method-assign]

    result = generator.generate_portrait("Bald Eagle", "Haliaeetus leucocephalus")
    assert result.image_bytes == b"png"
    assert calls == 3
    assert sleeps == list(generator_module.SERVER_ERROR_RETRY_DELAYS_SECONDS)


def test_503_gives_up_after_retries(monkeypatch) -> None:
    from bird_cards import generator as generator_module

    monkeypatch.setattr(generator_module.time, "sleep", lambda _: None)
    generator = GoogleImageGenerator("test-key", "gemini-3.1-flash-image")
    calls = 0

    def unavailable(**kwargs):
        nonlocal calls
        calls += 1
        raise _server_error(503)

    generator._client.interactions.create = unavailable  # type: ignore[method-assign]

    with pytest.raises(GenerationError, match="503"):
        generator.generate_portrait("Bald Eagle", "Haliaeetus leucocephalus")
    assert calls == 1 + len(generator_module.SERVER_ERROR_RETRY_DELAYS_SECONDS)


def test_portrait_without_text_asks_for_cues_separately() -> None:
    from types import SimpleNamespace as NS

    generator = GoogleImageGenerator("test-key", "gemini-3.1-flash-image")
    requests: list[list[str]] = []

    def create(**kwargs):
        requests.append(kwargs["response_modalities"])
        if "image" in kwargs["response_modalities"]:
            return NS(output_image=NS(data=b"png"), steps=[NS(type="model_output", content=[NS(type="image", data=b"png")])])
        return NS(output_image=None, steps=[NS(type="model_output", content=[NS(type="text", text="White head.\nYellow bill.")])])

    generator._client.interactions.create = create  # type: ignore[method-assign]

    result = generator.generate_portrait("Bald Eagle", "Haliaeetus leucocephalus")
    assert requests == [["text", "image"], ["text"]]
    assert result.image_bytes == b"png"
    assert result.identification_cues == "White head.\nYellow bill."
