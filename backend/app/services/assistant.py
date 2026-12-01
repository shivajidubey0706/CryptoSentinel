"""Server-side client for the Ask AI assistant.

Provider-agnostic: Anthropic's Messages API or any OpenAI-compatible Chat
Completions endpoint, chosen with AI_PROVIDER (or automatically from whichever
API key is set). Keys are read from the environment on the server and are
never logged, returned to clients or sent anywhere except the provider.

The AI_* / *_API_KEY values in backend/.env are re-read whenever that file
changes, so pasting a key in works without restarting the backend (uvicorn's
--reload only watches .py files).

Errors are mapped to a small set of codes so the UI can explain them
(not configured, key rejected, quota, rate limit, provider down, timeout,
refusal).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import dotenv_values

from app.config import settings

log = logging.getLogger("cryptosentinel.assistant")

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_DEFAULT_MODEL = "claude-opus-5-5"
# Server-side refusal fallback ("default" routing); not offered for Haiku models.
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"
TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests swap in a mock transport; production uses the network

_ENV_KEYS = ("AI_PROVIDER", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "AI_MODEL", "AI_EFFORT", "AI_MAX_TOKENS", "AI_TIMEOUT_SECONDS")
_env_cache: dict = {"mtime": None, "values": {}}


class AssistantError(Exception):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class AIConfig:
    provider: str
    anthropic_api_key: str
    openai_api_key: str
    openai_base_url: str
    model: str
    effort: str
    max_tokens: int
    timeout: float


@dataclass(frozen=True)
class ProviderConfig:
    provider: str | None
    model: str | None
    configured: bool
    reason: str | None


def _env_file_values() -> dict:
    """Current AI values from backend/.env, re-read only when the file changes.
    Empty values count as unset. Returns {} when there is no file."""
    path: Path | None = settings.ai_env_file
    if path is None or not path.is_file():
        return {}
    mtime = path.stat().st_mtime
    if _env_cache["mtime"] != mtime:
        raw = dotenv_values(path)
        _env_cache["values"] = {k: v.strip() for k, v in raw.items() if k in _ENV_KEYS and v and v.strip()}
        _env_cache["mtime"] = mtime
    return _env_cache["values"]


def ai_config() -> AIConfig:
    """Settings loaded at start-up, overridden by real process environment
    variables and then by the live contents of backend/.env."""
    live = {**{k: os.environ[k].strip() for k in _ENV_KEYS if os.environ.get(k, "").strip()}, **_env_file_values()} \
        if settings.ai_env_file is not None else {}

    def get(name: str, current):
        return live.get(name, current)

    try:
        max_tokens = int(get("AI_MAX_TOKENS", settings.ai_max_tokens))
        timeout = float(get("AI_TIMEOUT_SECONDS", settings.ai_timeout_seconds))
    except ValueError:
        max_tokens, timeout = settings.ai_max_tokens, settings.ai_timeout_seconds
    return AIConfig(
        provider=get("AI_PROVIDER", settings.ai_provider).lower(),
        anthropic_api_key=get("ANTHROPIC_API_KEY", settings.anthropic_api_key),
        openai_api_key=get("OPENAI_API_KEY", settings.openai_api_key),
        openai_base_url=get("OPENAI_BASE_URL", settings.openai_base_url).rstrip("/"),
        model=get("AI_MODEL", settings.ai_model),
        effort=get("AI_EFFORT", settings.ai_effort).lower(),
        max_tokens=max(256, min(max_tokens, 64_000)),
        timeout=max(5.0, min(timeout, 300.0)),
    )


def provider_config(cfg: AIConfig | None = None) -> ProviderConfig:
    cfg = cfg or ai_config()
    where = str(settings.ai_env_file) if settings.ai_env_file else "backend/.env"
    provider = cfg.provider or ("anthropic" if cfg.anthropic_api_key else "openai" if cfg.openai_api_key else "")
    if not provider:
        return ProviderConfig(None, None, False,
                              f"No AI provider key is set on the server. Add ANTHROPIC_API_KEY=… (or OPENAI_API_KEY=… plus AI_MODEL=…) "
                              f"to {where}; it is picked up within a few seconds, no restart needed.")
    if provider not in {"anthropic", "openai"}:
        return ProviderConfig(provider, None, False, f"AI_PROVIDER must be 'anthropic' or 'openai', not '{provider[:20]}'.")
    key = cfg.anthropic_api_key if provider == "anthropic" else cfg.openai_api_key
    if not key:
        env = "ANTHROPIC_API_KEY" if provider == "anthropic" else "OPENAI_API_KEY"
        return ProviderConfig(provider, None, False, f"AI_PROVIDER is '{provider}' but {env} is not set in {where}.")
    model = cfg.model or (ANTHROPIC_DEFAULT_MODEL if provider == "anthropic" else "")
    if not model:
        return ProviderConfig(provider, None, False, "Set AI_MODEL to the model your OpenAI-compatible account offers.")
    return ProviderConfig(provider, model, True, None)


def _error_from_response(provider: str, status: int, body: bytes) -> AssistantError:
    text = body[:2000].decode("utf-8", "replace").lower()
    log.warning("AI provider %s returned HTTP %s", provider, status)  # never the body: it may echo the request
    if status in (401, 403):
        return AssistantError("ai_auth", "The AI provider rejected the server's API key. The site administrator needs to check it.", 503)
    if status == 404 or "model" in text and ("not found" in text or "does not exist" in text):
        return AssistantError("ai_model", "The configured AI model is not available to this API key. Check AI_MODEL.", 503)
    if status == 429 or status == 402:
        if any(s in text for s in ("insufficient_quota", "credit balance", "billing", "quota")):
            return AssistantError("ai_quota", "The AI provider's usage quota or credit for this site is used up.", 429)
        return AssistantError("ai_rate_limited", "The AI provider is rate-limiting requests. Try again in a minute.", 429)
    if status == 400:
        return AssistantError("ai_bad_request", "The AI provider rejected the request. Try a shorter question or start a new chat.", 502)
    return AssistantError("ai_unavailable", "The AI provider is unavailable right now. Try again shortly.", 502)


def _request(cfg: AIConfig, model: str, provider: str, system: str, messages: list[dict]) -> tuple[str, dict, dict]:
    if provider == "anthropic":
        headers = {"x-api-key": cfg.anthropic_api_key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}
        # Thinking is on by default on current Claude models and its tokens count
        # towards max_tokens, so the cap must leave room for the visible answer.
        body: dict = {"model": model, "max_tokens": cfg.max_tokens, "system": system, "messages": messages, "stream": True}
        if cfg.effort in {"low", "medium", "high", "xhigh", "max"}:
            body["output_config"] = {"effort": cfg.effort}
        if "haiku" not in model:
            headers["anthropic-beta"] = ANTHROPIC_FALLBACK_BETA
            body["fallbacks"] = "default"
        return ANTHROPIC_URL, headers, body
    headers = {"authorization": f"Bearer {cfg.openai_api_key}", "content-type": "application/json"}
    body = {"model": model, "stream": True, "messages": [{"role": "system", "content": system}, *messages]}
    # OpenAI's own API wants max_completion_tokens (reasoning models reject
    # max_tokens); other OpenAI-compatible services use max_tokens.
    body["max_completion_tokens" if "api.openai.com" in cfg.openai_base_url else "max_tokens"] = cfg.max_tokens
    return f"{cfg.openai_base_url}/chat/completions", headers, body


@dataclass
class _StreamState:
    stop_reason: str | None = None


def _parse_event(provider: str, data: str, state: _StreamState) -> tuple[str | None, bool]:
    """Returns (text delta, finished) for one SSE data line."""
    if provider == "openai":
        if data.strip() == "[DONE]":
            return None, True
        obj = json.loads(data)
        if obj.get("error"):
            raise AssistantError("ai_unavailable", "The AI provider reported an error while answering.", 502)
        choice = (obj.get("choices") or [{}])[0]
        if choice.get("finish_reason"):
            state.stop_reason = {"length": "max_tokens", "content_filter": "refusal"}.get(choice["finish_reason"], choice["finish_reason"])
        return (choice.get("delta") or {}).get("content"), False
    obj = json.loads(data)
    kind = obj.get("type")
    # Only visible text is forwarded; thinking blocks and fallback markers are skipped.
    if kind == "content_block_delta" and (obj.get("delta") or {}).get("type") == "text_delta":
        return obj["delta"].get("text"), False
    if kind == "message_delta":
        state.stop_reason = (obj.get("delta") or {}).get("stop_reason") or state.stop_reason
    if kind == "error":
        err = (obj.get("error") or {}).get("type", "")
        if err in {"rate_limit_error"}:
            raise AssistantError("ai_rate_limited", "The AI provider is rate-limiting requests. Try again in a minute.", 429)
        raise AssistantError("ai_unavailable", "The AI provider reported an error while answering.", 502)
    return None, kind == "message_stop"


async def open_stream(system: str, messages: list[dict]) -> AsyncIterator[str]:
    """Starts the provider request and checks its status *before* returning,
    so configuration, key and quota errors become proper HTTP errors instead
    of a half-sent stream. Returns an iterator of text deltas; a refusal or a
    truncated answer raises AssistantError at the end of the stream."""
    cfg = ai_config()
    pc = provider_config(cfg)
    if not pc.configured:
        raise AssistantError("ai_not_configured", pc.reason or "AI is not configured.", 503)
    url, headers, body = _request(cfg, pc.model or "", pc.provider or "", system, messages)
    client = httpx.AsyncClient(timeout=httpx.Timeout(cfg.timeout, connect=10.0), transport=TRANSPORT)
    try:
        resp = await client.send(client.build_request("POST", url, headers=headers, json=body), stream=True)
    except httpx.TimeoutException:
        await client.aclose()
        raise AssistantError("ai_timeout", "The AI provider did not respond in time. Try again.", 504) from None
    except httpx.HTTPError:
        await client.aclose()
        log.warning("AI provider %s unreachable", pc.provider)
        raise AssistantError("ai_unavailable", "Cannot reach the AI provider from the server right now.", 502) from None
    if resp.status_code != 200:
        data = await resp.aread()
        await resp.aclose()
        await client.aclose()
        raise _error_from_response(pc.provider or "", resp.status_code, data)

    async def deltas() -> AsyncIterator[str]:
        state = _StreamState()
        try:
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    text, finished = _parse_event(pc.provider or "", line[5:].strip(), state)
                except json.JSONDecodeError:
                    continue
                if text:
                    yield text
                if finished:
                    break
        except httpx.TimeoutException:
            raise AssistantError("ai_timeout", "The AI provider stopped responding part-way through.", 504) from None
        except httpx.HTTPError:
            raise AssistantError("ai_unavailable", "The connection to the AI provider was interrupted.", 502) from None
        finally:
            await resp.aclose()
            await client.aclose()
        if state.stop_reason == "refusal":
            raise AssistantError("ai_refused", "The AI provider declined to answer this question. Try rephrasing it.", 200)
        if state.stop_reason == "max_tokens":
            raise AssistantError("ai_truncated", "The answer was cut off at the length limit (AI_MAX_TOKENS).", 200)

    return deltas()
