from __future__ import annotations

import asyncio
import ctypes
import gc
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from google import genai
from google.genai import types

GEMINI_TIMEOUT_SECONDS = 30
_gemini_semaphore = asyncio.Semaphore(4)
_MAX_PENDING_REQUESTS = 16
_pending_requests = 0
_MEMORY_PRESSURE_LIMIT_MB = 430.0
_fallback_models: dict[int, "GeminiModel"] = {}

_SUPPORTED_TG_TAGS = {"b", "i", "u", "s", "code", "pre", "a", "blockquote", "tg-spoiler"}


@dataclass(frozen=True)
class GeminiModel:
    client: genai.Client
    model_name: str
    system_instruction: str | None = None
    safety_settings: list[types.SafetySetting] | None = None


def default_safety_settings() -> list[types.SafetySetting]:
    return [
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
    ]


def create_genai_client(api_key: str) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version="v1beta"),
    )


def make_audio_part(audio_bytes: bytes, mime_type: str = "audio/ogg") -> types.Part:
    return types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)


def sanitize_telegram_html(text: str) -> str:
    """Normalize LLM output into safe Telegram HTML (converts <br>, <p>, <strong>, strips unsupported tags)."""
    if not text:
        return ""
    s = text
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|h[1-6])>", "\n\n", s)
    s = re.sub(r"(?i)<(p|div|h[1-6]|ul|ol)(?:\s+[^>]*)?>", "", s)
    s = re.sub(r"(?i)<li(?:\s+[^>]*)?>", "• ", s)
    s = re.sub(r"(?i)</li>", "\n", s)
    s = re.sub(r"(?i)<(/?)strong>", r"<\1b>", s)
    s = re.sub(r"(?i)<(/?)em>", r"<\1i>", s)

    def _keep_supported(match: re.Match[str]) -> str:
        tag = match.group(2).lower()
        return match.group(0) if tag in _SUPPORTED_TG_TAGS else ""

    s = re.sub(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)(?:\s+[^>]*)?>", _keep_supported, s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def strip_html_tags(text: str) -> str:
    """Strip HTML tags for safe plain-text intermediate streaming previews."""
    if not text:
        return ""
    s = re.sub(r"(?i)<br\s*/?>", "\n", text)
    s = re.sub(r"</?[a-zA-Z][^>]*>", "", s)
    s = re.sub(r"<[a-zA-Z/][^>]*$", "", s)  # drop incomplete trailing tag mid-chunk
    return s.strip()


def register_fallback_model(primary_model: Any, fallback_model: Any | None) -> None:
    if primary_model is None or fallback_model is None or fallback_model is primary_model:
        return
    _fallback_models[id(primary_model)] = fallback_model


def rss_mb() -> float | None:
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    kib = int(line.split()[1])
                    return kib / 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def release_unused_memory() -> tuple[float | None, float | None]:
    before = rss_mb()
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError, TypeError):
        pass
    return before, rss_mb()


def _format_rss(value: float | None) -> str:
    return f"{value:.1f}" if value is not None else "unknown"


async def memory_maintenance() -> None:
    while True:
        await asyncio.sleep(60 * 60)
        before, after = await asyncio.to_thread(release_unused_memory)
        logging.info(
            "MEMORY_MAINTENANCE rss_before_mb=%s rss_after_mb=%s",
            _format_rss(before),
            _format_rss(after),
        )


def _build_config(model: GeminiModel, safety_settings: Any | None = None) -> types.GenerateContentConfig:
    effective_safety = safety_settings if safety_settings is not None else model.safety_settings
    return types.GenerateContentConfig(
        system_instruction=model.system_instruction,
        safety_settings=effective_safety,
    )


async def _check_memory_pressure(model_name: str) -> None:
    current_rss = rss_mb()
    if current_rss is not None and current_rss >= _MEMORY_PRESSURE_LIMIT_MB:
        before, after = await asyncio.to_thread(release_unused_memory)
        logging.warning(
            "MEMORY_PRESSURE_BEFORE_GEMINI model=%s rss_before_mb=%s rss_after_mb=%s",
            model_name,
            _format_rss(before),
            _format_rss(after),
        )
        if after is not None and after >= _MEMORY_PRESSURE_LIMIT_MB:
            raise RuntimeError("Gemini skipped due to high memory pressure")


async def _run_model_call(
    model: GeminiModel,
    content: Any,
    *,
    safety_settings: Any | None = None,
) -> Any:
    model_name = getattr(model, "model_name", type(model).__name__)
    await _check_memory_pressure(model_name)

    logging.info("GEMINI_REQUEST_STARTED model=%s rss_mb=%s", model_name, _format_rss(rss_mb()))
    try:
        config = _build_config(model, safety_settings=safety_settings)
        return await asyncio.wait_for(
            model.client.aio.models.generate_content(
                model=model.model_name,
                contents=content,
                config=config,
            ),
            timeout=GEMINI_TIMEOUT_SECONDS + 5,
        )
    except asyncio.TimeoutError:
        logging.error("GEMINI_REQUEST_TIMEOUT model=%s", model_name)
        raise
    finally:
        before, after = await asyncio.to_thread(release_unused_memory)
        logging.info(
            "GEMINI_REQUEST_FINISHED model=%s rss_before_trim_mb=%s rss_after_trim_mb=%s",
            model_name,
            _format_rss(before),
            _format_rss(after),
        )


async def generate_content(
    model: GeminiModel,
    content: Any,
    *,
    allow_fallback: bool = True,
    safety_settings: Any | None = None,
    **kwargs: Any,
) -> Any:
    """Run a bounded async Gemini request with automatic fallback."""
    global _pending_requests
    if _pending_requests >= _MAX_PENDING_REQUESTS:
        logging.warning("GEMINI_QUEUE_FULL pending=%s", _pending_requests)
        raise RuntimeError("Gemini request queue is full")
    _pending_requests += 1

    try:
        async with _gemini_semaphore:
            try:
                return await _run_model_call(model, content, safety_settings=safety_settings)
            except Exception as exc:
                fallback = _fallback_models.get(id(model)) if allow_fallback else None
                if fallback is None:
                    raise
                logging.warning(
                    "GEMINI_FALLBACK_TRIGGERED primary=%s fallback=%s error_type=%s error=%s",
                    getattr(model, "model_name", type(model).__name__),
                    getattr(fallback, "model_name", type(fallback).__name__),
                    type(exc).__name__,
                    exc,
                )
                return await _run_model_call(fallback, content, safety_settings=safety_settings)
    finally:
        _pending_requests -= 1


async def _run_model_stream(
    model: GeminiModel,
    content: Any,
    *,
    on_update: Callable[[str], Awaitable[None]] | None = None,
    min_update_interval: float = 1.0,
    safety_settings: Any | None = None,
) -> str:
    model_name = getattr(model, "model_name", type(model).__name__)
    await _check_memory_pressure(model_name)

    logging.info("GEMINI_STREAM_STARTED model=%s rss_mb=%s", model_name, _format_rss(rss_mb()))
    chunks: list[str] = []
    last_sent_at = 0.0
    last_sent_len = 0

    try:
        config = _build_config(model, safety_settings=safety_settings)
        stream = await asyncio.wait_for(
            model.client.aio.models.generate_content_stream(
                model=model.model_name,
                contents=content,
                config=config,
            ),
            timeout=GEMINI_TIMEOUT_SECONDS,
        )
        async with asyncio.timeout(GEMINI_TIMEOUT_SECONDS + 25):
            async for chunk in stream:
                piece = getattr(chunk, "text", None) or ""
                if not piece:
                    continue
                chunks.append(piece)
                if on_update is not None:
                    now = time.monotonic()
                    accumulated = "".join(chunks)
                    if len(accumulated) > last_sent_len and (now - last_sent_at >= min_update_interval or last_sent_at == 0.0 and len(accumulated) >= 40):
                        preview = strip_html_tags(accumulated)
                        if preview:
                            try:
                                await on_update(preview)
                            except Exception:
                                pass
                            last_sent_at = now
                            last_sent_len = len(accumulated)
        return sanitize_telegram_html("".join(chunks))
    except asyncio.TimeoutError:
        logging.error("GEMINI_STREAM_TIMEOUT model=%s received_chars=%s", model_name, sum(len(c) for c in chunks))
        if chunks:
            return sanitize_telegram_html("".join(chunks))
        raise
    finally:
        before, after = await asyncio.to_thread(release_unused_memory)
        logging.info(
            "GEMINI_STREAM_FINISHED model=%s chars=%s rss_before_trim_mb=%s rss_after_trim_mb=%s",
            model_name,
            sum(len(c) for c in chunks),
            _format_rss(before),
            _format_rss(after),
        )


async def stream_content(
    model: GeminiModel,
    content: Any,
    *,
    on_update: Callable[[str], Awaitable[None]] | None = None,
    min_update_interval: float = 1.0,
    allow_fallback: bool = True,
    safety_settings: Any | None = None,
) -> str:
    """Stream a Gemini response with throttled UI updates and automatic fallback."""
    global _pending_requests
    if _pending_requests >= _MAX_PENDING_REQUESTS:
        logging.warning("GEMINI_QUEUE_FULL pending=%s", _pending_requests)
        raise RuntimeError("Gemini request queue is full")
    _pending_requests += 1

    try:
        async with _gemini_semaphore:
            try:
                return await _run_model_stream(
                    model,
                    content,
                    on_update=on_update,
                    min_update_interval=min_update_interval,
                    safety_settings=safety_settings,
                )
            except Exception as exc:
                fallback = _fallback_models.get(id(model)) if allow_fallback else None
                if fallback is None:
                    raise
                logging.warning(
                    "GEMINI_STREAM_FALLBACK_TRIGGERED primary=%s fallback=%s error_type=%s error=%s",
                    getattr(model, "model_name", type(model).__name__),
                    getattr(fallback, "model_name", type(fallback).__name__),
                    type(exc).__name__,
                    exc,
                )
                return await _run_model_stream(
                    fallback,
                    content,
                    on_update=on_update,
                    min_update_interval=min_update_interval,
                    safety_settings=safety_settings,
                )
    finally:
        _pending_requests -= 1


def make_telegram_stream_updater(
    message: Any,
    *,
    prefix: str = "",
    cursor: str = " ▌",
    max_chars: int = 3900,
) -> Callable[[str], Awaitable[None]]:
    """Build a safe plain-text edit_text callback for live Telegram streaming."""
    last_text = ""

    async def _update(preview: str) -> None:
        nonlocal last_text
        body = preview[:max_chars]
        rendered = f"{prefix}{body}{cursor}" if prefix else f"{body}{cursor}"
        if rendered == last_text:
            return
        last_text = rendered
        try:
            await message.edit_text(rendered, parse_mode=None)
        except Exception:
            pass

    return _update
