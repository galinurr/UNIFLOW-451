"""Gemini provider: provider choice and JSON handling, with a fake client
(no network, no API key needed)."""
import json

import pytest

from ai.llm import AIProviderError, GeminiProvider
from ai import service


class FakeModels:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if isinstance(self.reply, Exception):
            raise self.reply
        return type("Resp", (), {"text": self.reply})()


class FakeClient:
    def __init__(self, reply):
        self.models = FakeModels(reply)


def provider(reply):
    return GeminiProvider("key", "gemini-2.5-flash", client=FakeClient(reply))


# --- provider choice --------------------------------------------------------
def test_no_key_means_rules(monkeypatch):
    monkeypatch.setattr(service, "_settings", lambda: ({}, 0.5))
    assert service.get_llm_provider() is None


def test_key_without_sdk_falls_back_to_rules(monkeypatch):
    def broken(*args, **kwargs):
        raise AIProviderError("The 'google-genai' package is not installed.")
    monkeypatch.setattr(service, "_settings", lambda: ({"GEMINI_API_KEY": "g"}, 0.5))
    monkeypatch.setattr(service, "GeminiProvider", broken)
    assert service.get_llm_provider() is None


def test_key_gives_gemini_with_default_model(monkeypatch):
    made = {}
    monkeypatch.setattr(service, "_settings", lambda: ({"GEMINI_API_KEY": "g"}, 0.5))
    monkeypatch.setattr(service, "GeminiProvider", lambda key, model: made.update(key=key, model=model) or "p")
    assert service.get_llm_provider() == "p"
    assert made == {"key": "g", "model": "gemini-2.5-flash"}


# --- JSON handling ----------------------------------------------------------
def test_classify_parses_json():
    p = provider('{"type": "other", "confidence": 0.3}')
    assert p.classify("some text") == {"type": "other", "confidence": 0.3}
    call = p.client.models.calls[0]
    assert call["model"] == "gemini-2.5-flash"
    assert call["config"]["response_mime_type"] == "application/json"


def test_markdown_fences_are_stripped():
    p = provider('```json\n{"bullets": ["a", "b"]}\n```')
    assert p.summarize("text") == ["a", "b"]


@pytest.mark.parametrize("reply", ["not json", "", RuntimeError("429 RESOURCE_EXHAUSTED")])
def test_bad_answers_raise_provider_error(reply):
    with pytest.raises(AIProviderError):
        provider(reply).classify("text")


# --- Gemini Vision ------------------------------------------------------------
def test_vision_sends_the_file_and_returns_plain_text():
    p = provider("  СПРАВКА\nДана студенту  ")
    assert p.read_text(b"\xff\xd8\xff", "image/jpeg") == "СПРАВКА\nДана студенту"
    call = p.client.models.calls[0]
    assert call["contents"][0] == {"inline_data": {"mime_type": "image/jpeg", "data": b"\xff\xd8\xff"}}
    assert call["config"]["response_mime_type"] == "text/plain"


def test_vision_api_error_raises_provider_error():
    with pytest.raises(AIProviderError):
        provider(RuntimeError("429")).read_text(b"x", "image/png")


def test_vision_module_without_key_is_unavailable(monkeypatch):
    from ai import vision
    monkeypatch.setattr(service, "get_llm_provider", lambda: None)
    with pytest.raises(vision.VisionUnavailable):
        vision.read_text(b"x", "image/png")


def test_vision_module_rejects_too_large_files(monkeypatch):
    from ai import vision
    monkeypatch.setattr(service, "get_llm_provider", lambda: provider("text"))
    with pytest.raises(vision.VisionUnavailable):
        vision.read_text(b"x" * (vision.MAX_VISION_BYTES + 1), "image/png")


def test_vision_failure_has_a_user_message(monkeypatch):
    from ai import vision
    monkeypatch.setattr(service, "get_llm_provider", lambda: provider(RuntimeError("quota")))
    with pytest.raises(vision.VisionUnavailable, match="try again later"):
        vision.read_text(b"x", "image/png")

