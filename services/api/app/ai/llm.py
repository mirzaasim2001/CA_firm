"""LLM provider abstraction.

Two backends behind one interface:

  ollama    - a local open-source model. No API key, no data leaves the machine,
              free to run. Weaker at long structured extraction.
  anthropic - Claude. Costs money and sends data to a third party, but is far
              more reliable on the extraction and reasoning work here.

Set LLM_PROVIDER to choose. Everything downstream (bank parser, reconciliation
explainer, knowledge assistant, working-paper review) calls `complete` and
`complete_json` and neither knows nor cares which is active.

For a CA practice the choice is not only cost: client financial data going to a
third-party API may be a problem for you, and a local model keeps it in-house.
That is the main reason this abstraction exists rather than hard-coding Claude.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from fastapi import HTTPException, status

from ..config import settings

_anthropic_client = None


def provider() -> str:
    return settings.llm_provider


def available() -> bool:
    if settings.llm_provider == "ollama":
        return bool(settings.ollama_url and settings.ollama_model)
    return bool(settings.anthropic_api_key)


def model_name() -> str | None:
    if not available():
        return None
    return (
        settings.ollama_model
        if settings.llm_provider == "ollama"
        else settings.claude_model
    )


def _unavailable() -> HTTPException:
    if settings.llm_provider == "ollama":
        detail = (
            "Ollama is not configured. Set OLLAMA_URL and OLLAMA_MODEL, and make "
            "sure the model has been pulled."
        )
    else:
        detail = "ANTHROPIC_API_KEY is not set - AI features are disabled."
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail)


async def complete(
    *,
    system: str,
    prompt: str,
    max_tokens: int = 4096,
    temperature: float = 0.0,
    json_mode: bool = False,
) -> str:
    """Single-turn completion. Temperature 0 by default - this is extraction and
    reconciliation work, where the same input should give the same answer."""
    if not available():
        raise _unavailable()

    if settings.llm_provider == "ollama":
        return await _ollama(
            system=system,
            prompt=prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=json_mode,
        )
    return await _anthropic(
        system=system, prompt=prompt, max_tokens=max_tokens, temperature=temperature
    )


async def complete_json(*, system: str, prompt: str, max_tokens: int = 8192) -> Any:
    """Completion constrained to JSON, with a salvage pass.

    Small local models in particular like to wrap JSON in prose or a code fence
    even when told not to, so we extract the outermost JSON value rather than
    failing the whole request.
    """
    raw = await complete(
        system=system + "\n\nRespond with JSON only. No prose, no code fences.",
        prompt=prompt,
        max_tokens=max_tokens,
        json_mode=True,
    )
    return parse_json(raw)


def parse_json(raw: str) -> Any:
    text = raw.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Strip a markdown fence if the model added one.
    fence = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.DOTALL)
    if fence:
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError:
            text = fence.group(1)

    # Last resort: the outermost bracketed value.
    match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Model returned malformed JSON: {exc}",
            ) from exc

    raise HTTPException(
        status.HTTP_502_BAD_GATEWAY, "Model returned no parseable JSON."
    )


# ------------------------------------------------------------------ ollama


async def _ollama(
    *,
    system: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    json_mode: bool,
) -> str:
    payload: dict[str, Any] = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": {
            "temperature": temperature,
            "num_predict": max_tokens,
            # Ollama defaults to a 2048-token context, which silently truncates a
            # bank statement mid-way and produces a plausible-looking but
            # incomplete answer. This is the single most important setting here.
            "num_ctx": settings.ollama_context,
        },
    }
    if json_mode:
        payload["format"] = "json"

    try:
        async with httpx.AsyncClient(timeout=settings.llm_timeout) as client:
            res = await client.post(
                f"{settings.ollama_url}/api/chat", json=payload
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Could not reach Ollama at {settings.ollama_url}: {exc}",
        ) from exc

    if res.status_code == 404:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Model '{settings.ollama_model}' is not pulled. "
            f"Run: docker compose exec ollama ollama pull {settings.ollama_model}",
        )
    if res.status_code >= 400:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Ollama error {res.status_code}: {res.text[:300]}"
        )

    return (res.json().get("message") or {}).get("content", "")


# --------------------------------------------------------------- anthropic


async def _anthropic(
    *, system: str, prompt: str, max_tokens: int, temperature: float
) -> str:
    global _anthropic_client
    if _anthropic_client is None:
        from anthropic import AsyncAnthropic

        _anthropic_client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    response = await _anthropic_client.messages.create(
        model=settings.claude_model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(b.text for b in response.content if b.type == "text")


async def health() -> dict:
    """Is the configured provider actually reachable and loaded?"""
    if not available():
        return {"provider": settings.llm_provider, "available": False, "reason": "not configured"}

    if settings.llm_provider == "ollama":
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                res = await client.get(f"{settings.ollama_url}/api/tags")
            models = [m["name"] for m in res.json().get("models", [])]
            pulled = any(
                m == settings.ollama_model or m.startswith(f"{settings.ollama_model}:")
                for m in models
            )
            return {
                "provider": "ollama",
                "available": pulled,
                "model": settings.ollama_model,
                "models_present": models,
                "reason": None if pulled else "model not pulled",
            }
        except Exception as exc:
            return {"provider": "ollama", "available": False, "reason": str(exc)}

    return {"provider": "anthropic", "available": True, "model": settings.claude_model}
