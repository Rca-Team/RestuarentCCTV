"""Pluggable LLM providers.

Default: Google Gemini (`GEMINI_API_KEY`). Optional: Sarvam AI (`SARVAM_API_KEY`)
for Hindi / Indic text. When no key is set the app uses `FallbackProvider`, which
never calls the network — the rest of the product keeps working on rules.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Protocol

log = logging.getLogger("llm")

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
SARVAM_CHAT_URL = "https://api.sarvam.ai/v2/chat/completions"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"


class LLMProvider(Protocol):
    name: str

    def available(self) -> bool: ...
    def complete(self, system: str, user: str, json_mode: bool = False) -> str: ...


def extract_json(text: str) -> dict | list | None:
    """Parse JSON from a model reply, including fenced ```json blocks."""
    if not text:
        return None
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if fence:
        raw = fence.group(1).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start:end + 1])
            except json.JSONDecodeError:
                return None
        start, end = raw.find("["), raw.rfind("]")
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start:end + 1])
            except json.JSONDecodeError:
                return None
        return None


class FallbackProvider:
    """No network. Callers must use their own rule-based path when this is active."""

    name = "fallback"

    def available(self) -> bool:
        return False

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        raise RuntimeError("no LLM key configured")


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash", timeout: float = 20.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def available(self) -> bool:
        return bool(self.api_key)

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        body: dict = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        url = GEMINI_URL.format(model=self.model)
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "X-goog-api-key": self.api_key},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:400]
            raise RuntimeError(f"gemini HTTP {e.code}: {detail}") from e
        parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise RuntimeError("gemini returned empty text")
        return text


class SarvamProvider:
    name = "sarvam"

    def __init__(self, api_key: str, model: str = "sarvam-105b", timeout: float = 25.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def available(self) -> bool:
        return bool(self.api_key)

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
        }
        req = urllib.request.Request(
            SARVAM_CHAT_URL, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "api-subscription-key": self.api_key},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:400]
            raise RuntimeError(f"sarvam HTTP {e.code}: {detail}") from e
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise RuntimeError("sarvam returned empty text")
        return text

    def tts(self, text: str, language_code: str = "hi-IN") -> bytes | None:
        """Return WAV bytes, or None on failure. Never raises into the request path."""
        if not self.api_key or not text:
            return None
        body = {
            "text": text[:2400],
            "language_code": language_code,
            "model": os.getenv("SARVAM_TTS_MODEL", "bulbul:v3"),
            "speaker": os.getenv("SARVAM_TTS_SPEAKER", "shubh"),
        }
        req = urllib.request.Request(
            SARVAM_TTS_URL, data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "api-subscription-key": self.api_key},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
            import base64
            audios = data.get("audios") or []
            return base64.b64decode(audios[0]) if audios else None
        except Exception as e:
            log.warning("sarvam TTS failed: %s", e)
            return None


def gemini_key() -> str:
    return (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()


def sarvam_key() -> str:
    return (os.getenv("SARVAM_API_KEY") or "").strip()


def get_provider(prefer_indic: bool = False) -> LLMProvider:
    """Pick a provider. Indic preference uses Sarvam when that key is set."""
    forced = (os.getenv("AI_PROVIDER") or "").strip().lower()
    if forced == "fallback":
        return FallbackProvider()
    if forced == "sarvam" and sarvam_key():
        return SarvamProvider(sarvam_key(), os.getenv("SARVAM_MODEL", "sarvam-105b"))
    if forced == "gemini" and gemini_key():
        return GeminiProvider(gemini_key(), os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    if prefer_indic and sarvam_key():
        return SarvamProvider(sarvam_key(), os.getenv("SARVAM_MODEL", "sarvam-105b"))
    if gemini_key():
        return GeminiProvider(gemini_key(), os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    if sarvam_key():
        return SarvamProvider(sarvam_key(), os.getenv("SARVAM_MODEL", "sarvam-105b"))
    return FallbackProvider()


def complete_with_backup(system: str, user: str, json_mode: bool = False,
                         prefer_indic: bool = False) -> tuple[str | None, str, str | None]:
    """Call the chosen model. If it errors, try the other configured model before giving up.

    Returns (text, provider name, error). text is None when every model failed.
    """
    primary = get_provider(prefer_indic=prefer_indic)
    order = [primary]
    if primary.name != "sarvam" and sarvam_key():
        order.append(SarvamProvider(sarvam_key(), os.getenv("SARVAM_MODEL", "sarvam-105b")))
    if primary.name != "gemini" and gemini_key():
        order.append(GeminiProvider(gemini_key(), os.getenv("GEMINI_MODEL", "gemini-2.5-flash")))
    errors = []
    for provider in order:
        if not provider.available():
            continue
        try:
            return provider.complete(system, user, json_mode=json_mode), provider.name, None
        except Exception as e:
            errors.append(f"{provider.name}: {e}")
            log.warning("%s failed: %s", provider.name, e)
    return None, "fallback", "; ".join(errors) or None


def provider_status() -> dict:
    p = get_provider()
    return {
        "provider": p.name,
        "llm_available": p.available(),
        "gemini_configured": bool(gemini_key()),
        "sarvam_configured": bool(sarvam_key()),
        "gemini_model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        "fallback": not p.available(),
    }
