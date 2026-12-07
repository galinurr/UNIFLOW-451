"""Optional LLM provider: Google Gemini (GEMINI_API_KEY). The prompts live in
LLMProvider; GeminiProvider implements `_ask_json`, the call to the API.

Enabled only when an API key is set. Every answer is parsed as JSON;
anything that is not valid JSON raises AIProviderError so the service can
fall back to the rule-based provider. Business validation (allowed types,
grounding of values in the text) lives in ai/service.py and is applied to
every provider.
"""
import json
import re

from .schema import DOC_TYPES, FIELD_SCHEMAS, SUMMARY_MAX_BULLETS, SUMMARY_MIN_BULLETS

MAX_INPUT_CHARS = 15000


class AIProviderError(Exception):
    pass


def _strip_fences(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


class LLMProvider:
    """Shared prompts for every LLM. Subclasses implement `_ask_json(system,
    user)` -> parsed JSON, raising AIProviderError on any failure."""
    name = "llm"

    def _ask_json(self, system, user):  # pragma: no cover - abstract
        raise NotImplementedError

    def classify(self, text):
        system = (
            "You classify university documents. Answer with JSON only: "
            '{"type": <one of ' + ", ".join(DOC_TYPES) + '>, "confidence": <number 0..1>}. '
            "If you are not sure, answer type \"other\" with a low confidence. Never guess."
        )
        data = self._ask_json(system, "Document text:\n<<<\n" + text[:MAX_INPUT_CHARS] + "\n>>>")
        if not isinstance(data, dict):
            raise AIProviderError("classification answer is not an object")
        return {"type": data.get("type"), "confidence": data.get("confidence")}

    def extract(self, text, doc_type):
        fields = FIELD_SCHEMAS.get(doc_type, [])
        if not fields:
            return {}
        system = (
            "You extract fields from a university document. Answer with JSON only: an object whose keys are exactly "
            + ", ".join(fields)
            + '. Each value is {"value": <string copied verbatim from the document, or null>, '
            '"state": "ok" | "missing" | "unclear"}. '
            "If a field is not in the document use value null and state \"missing\". "
            "If it is present but illegible or ambiguous use state \"unclear\". "
            "Never invent, normalize or translate values."
        )
        data = self._ask_json(system, "Document text:\n<<<\n" + text[:MAX_INPUT_CHARS] + "\n>>>")
        if not isinstance(data, dict):
            raise AIProviderError("extraction answer is not an object")
        return data

    def summarize(self, text):
        system = (
            f"Summarize a university document in {SUMMARY_MIN_BULLETS}-{SUMMARY_MAX_BULLETS} short bullet points: "
            "key requirements, deadlines and required documents. Use only facts stated in the document; "
            "copy numbers and dates exactly. Answer in the document's language with JSON only: "
            '{"bullets": ["...", "..."]}.'
        )
        data = self._ask_json(system, "Document text:\n<<<\n" + text[:MAX_INPUT_CHARS] + "\n>>>")
        if not isinstance(data, dict) or not isinstance(data.get("bullets"), list):
            raise AIProviderError("summary answer has no bullets list")
        return data["bullets"]


# ---------------------------------------------------------------------------
# Concrete providers
# ---------------------------------------------------------------------------
class GeminiProvider(LLMProvider):
    """Google Gemini via the official `google-genai` SDK.

    Get a free key at https://aistudio.google.com/apikey and put it in
    GEMINI_API_KEY. JSON mode (response_mime_type) makes Gemini answer with
    pure JSON, so no markdown fences in normal use.
    """

    def __init__(self, api_key, model, timeout=20.0, client=None):
        self.model = model
        if client is not None:  # tests inject a fake client
            self.client = client
            self._types = None
            return
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:  # optional dependency
            raise AIProviderError("The 'google-genai' package is not installed.") from exc
        self._types = types
        self.client = genai.Client(api_key=api_key,
                                   http_options=types.HttpOptions(timeout=int(timeout * 1000)))

    def _config(self, system, mime="application/json", max_tokens=2048):
        options = {
            "system_instruction": system,
            "temperature": 0,
            "max_output_tokens": max_tokens,
            "response_mime_type": mime,
        }
        if self._types is None:
            return options
        # Gemini 2.5 Flash "thinks" before answering and the thinking counts
        # toward max_output_tokens; our tasks are short, so switch it off.
        if self.model.startswith("gemini-2.5-flash"):
            options["thinking_config"] = self._types.ThinkingConfig(thinking_budget=0)
        return self._types.GenerateContentConfig(**options)

    def _file_part(self, data, mime_type):
        if self._types is None:
            return {"inline_data": {"mime_type": mime_type, "data": data}}
        return self._types.Part.from_bytes(data=data, mime_type=mime_type)

    # ------------------------------------------------------------- Vision
    def read_text(self, data, mime_type):
        """Gemini Vision: transcribe the text of a photo or a scanned PDF.
        Returns plain text exactly as written (no translation, no fixes), so
        the usual grounding checks of US4/US5 still compare against it."""
        system = (
            "You are an OCR engine for university documents (Kazakh, Russian, English). "
            "Transcribe ALL text visible in the file exactly as written, in its original language. "
            "Keep the reading order and line breaks; write a table row as 'label: value'. "
            "Do not translate, correct, summarize or add anything. "
            "Write [unclear] for illegible words and [signature] / [stamp] where they appear. "
            "If there is no text at all, answer with an empty string."
        )
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[self._file_part(data, mime_type), "Transcribe this document."],
                config=self._config(system, mime="text/plain", max_tokens=8192))
            return (response.text or "").strip()
        except Exception as exc:  # network, invalid key, 429 quota, unsupported image ...
            raise AIProviderError(f"{type(exc).__name__}: {exc}") from exc

    def _ask_json(self, system, user):
        try:
            response = self.client.models.generate_content(
                model=self.model, contents=user, config=self._config(system))
            raw = response.text
            if not raw:
                raise AIProviderError("empty answer (blocked by safety filters or token limit)")
            return json.loads(_strip_fences(raw))
        except AIProviderError:
            raise
        except Exception as exc:  # network, invalid key, 429 quota, bad JSON ...
            raise AIProviderError(f"{type(exc).__name__}: {exc}") from exc
