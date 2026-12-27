"""Typhoon OCR client with validated responses, retrying, and rate limiting."""

from __future__ import annotations

import base64, io, json, os, re, threading, time
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image

# Prompts live with the API client because only this module uses them.
LAYOUT_PROMPT = """Read the image exactly as written. Return JSON only, without Markdown.
The top-level value must be an array. Each item must be
{"bbox": [x1, y1, x2, y2], "category": "text", "text": "..."}.
Bbox coordinates are 0-1000 relative to the image. Keep items in reading order.
Do not translate, infer missing text, or add explanations."""

CELL_PROMPT = """Read the handwritten or printed text in this single form cell.
Return only the text exactly as visible. Do not add labels, explanations, Markdown,
or guesses for characters that are not legible."""


class OCRConfigurationError(RuntimeError):
    pass


class OCRResponseError(RuntimeError):
    pass


@dataclass(frozen=True)
class OCRSettings:
    base_url: str = os.getenv("TYPHOON_BASE_URL", "https://api.opentyphoon.ai/v1")
    model: str = os.getenv("TYPHOON_OCR_MODEL", "typhoon-ocr")
    min_request_interval: float = float(os.getenv("TYPHOON_MIN_REQUEST_INTERVAL", "3.1"))
    max_retries: int = int(os.getenv("TYPHOON_MAX_RETRIES", "3"))


def upscale(image: Image.Image, min_long_side: int = 1600) -> Image.Image:
    image = image.convert("RGB")
    scale = min_long_side / max(image.size)
    if scale <= 1:
        return image
    return image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)


def to_data_url(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    payload = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{payload}"


def _json_payload(raw: str) -> Any:
    """Accept JSON optionally surrounded by a Markdown code fence; never truncate it."""
    if not isinstance(raw, str):
        raise OCRResponseError("OCR returned no text content")
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", raw, re.DOTALL | re.IGNORECASE)
    text = (match.group(1) if match else raw).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise OCRResponseError("OCR response was not valid JSON") from exc


class OCRService:
    def __init__(self, settings: OCRSettings | None = None, client: OpenAI | None = None) -> None:
        self.settings = settings or OCRSettings()
        self._client = client
        self._lock = threading.Lock()
        self._last_request_at = 0.0

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            load_dotenv()
            api_key = os.getenv("TYPHOON_API_KEY")
            if not api_key:
                raise OCRConfigurationError("Set TYPHOON_API_KEY in the environment or .env file")
            self._client = OpenAI(base_url=self.settings.base_url, api_key=api_key, timeout=45.0)
        return self._client

    def _wait_for_slot(self) -> None:
        with self._lock:
            delay = self.settings.min_request_interval - (time.monotonic() - self._last_request_at)
            if delay > 0:
                time.sleep(delay)
            self._last_request_at = time.monotonic()

    def _request(self, image: Image.Image, prompt: str, max_tokens: int) -> str:
        last_error: Exception | None = None
        for attempt in range(self.settings.max_retries + 1):
            self._wait_for_slot()
            try:
                response = self.client.chat.completions.create(
                    model=self.settings.model,
                    messages=[{"role": "user", "content": [
                        {"type": "image_url", "image_url": {"url": to_data_url(upscale(image))}},
                        {"type": "text", "text": prompt},
                    ]}],
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
                content = response.choices[0].message.content
                if not content:
                    raise OCRResponseError("OCR returned an empty response")
                return content.strip()
            except OCRResponseError:
                raise
            except Exception as exc:
                last_error = exc
                if attempt == self.settings.max_retries:
                    break
                time.sleep(min(2**attempt, 8))
        raise OCRResponseError("OCR request failed after retries") from last_error

    def read_layout(self, image: Image.Image) -> list[dict[str, Any]]:
        payload = _json_payload(self._request(image, LAYOUT_PROMPT, max_tokens=4096))
        if isinstance(payload, dict):
            payload = payload.get("elements")
        if not isinstance(payload, list):
            raise OCRResponseError("Layout response must be a JSON array")
        valid: list[dict[str, Any]] = []
        for element in payload:
            if not isinstance(element, dict) or not isinstance(element.get("text"), str):
                raise OCRResponseError("Each layout element must contain text")
            valid.append(element)
        return valid

    def read_image(self, image: Image.Image) -> str:
        return "\n".join(item["text"].strip() for item in self.read_layout(image) if item["text"].strip())

    def read_cell(self, image: Image.Image) -> str:
        raw = self._request(image, CELL_PROMPT, max_tokens=512)
        try:
            payload = _json_payload(raw)
        except OCRResponseError:
            return raw.strip()
        if isinstance(payload, dict):
            for key in ("text", "natural_text"):
                if isinstance(payload.get(key), str):
                    return payload[key].strip()
        return raw.strip()


_default_service: OCRService | None = None


def get_ocr_service() -> OCRService:
    global _default_service
    if _default_service is None:
        # Settings (model, URL, limiter) may also be supplied in .env.
        load_dotenv()
        _default_service = OCRService()
    return _default_service
