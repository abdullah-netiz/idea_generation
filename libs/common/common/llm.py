"""Hosted-LLM client. Every call goes THROUGH M5 (the only service allowed on the internet).

    llm = LLMClient(agent="skeptic", run_id=run_id)
    res = await llm.complete(system, user, schema=MyOutput)   # res.parsed is a MyOutput
    res.text, res.tokens_in, res.tokens_out, res.cost_usd, res.model

The provider must expose an OpenAI-compatible /chat/completions endpoint (OpenAI, Groq,
Gemini's OpenAI-compatible endpoint, OpenRouter, ...). M5 attaches the API key.
"""

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from .config import load_config
from .http import ServiceClient
from .replay import get_replay_store
from .settings import get_settings
from .tracing import Tracer

log = logging.getLogger(__name__)

JSON_RETRY_MSG = (
    "Your previous reply was not valid JSON for the required schema. "
    "Reply again with a single JSON object only, no prose, no code fences."
)


def llm_seed() -> int | None:
    """Sampling seed sent with every LLM request (env LLM_SEED, default 42; "" disables)."""
    raw = os.environ.get("LLM_SEED", "42").strip()
    return int(raw) if raw else None


class LLMError(Exception):
    pass


@dataclass
class LLMResult:
    text: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    model: str
    parsed: Any = None
    retries: int = 0


def price_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    prices = load_config("llm_prices").get("models", {})
    p = prices.get(model) or prices.get("default") or {"input_per_mtok": 0, "output_per_mtok": 0}
    return (tokens_in * p["input_per_mtok"] + tokens_out * p["output_per_mtok"]) / 1_000_000


def extract_json(text: str) -> Any:
    """Parse a JSON object from a model reply, tolerating ```json fences and surrounding prose."""
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            return json.loads(t[start : end + 1])
        raise


class LLMClient:
    def __init__(
        self,
        agent: str,
        run_id: str | None = None,
        *,
        tools: ServiceClient | None = None,
        tracer: Tracer | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        s = get_settings()
        self.agent = agent
        self.run_id = run_id
        self.tools = tools or ServiceClient(s.tools_url, name="tools", timeout=60)
        self.tracer = tracer or Tracer(run_id, agent)
        self.model = model or s.hosted_llm_model
        self.base_url = (base_url or s.hosted_llm_base_url).rstrip("/")

    async def complete(
        self,
        system: str,
        user: str,
        *,
        schema: type[BaseModel] | None = None,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        parent_step: int | None = None,
    ) -> LLMResult:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        want_json = json_mode or schema is not None
        result = await self._call(messages, want_json, max_tokens, temperature, parent_step)
        if not want_json:
            return result
        for attempt in range(2):
            try:
                data = extract_json(result.text)
                result.parsed = schema.model_validate(data) if schema else data
                return result
            except (json.JSONDecodeError, ValidationError, ValueError) as e:
                if attempt == 1:
                    raise LLMError(f"invalid JSON from {self.model}: {e}") from e
                log.info("invalid JSON from %s, retrying once", self.model)
                retry_msgs = messages + [
                    {"role": "assistant", "content": result.text},
                    {"role": "user", "content": JSON_RETRY_MSG},
                ]
                second = await self._call(
                    retry_msgs, want_json, max_tokens, temperature, parent_step
                )
                second.tokens_in += result.tokens_in
                second.tokens_out += result.tokens_out
                second.cost_usd += result.cost_usd
                second.retries = 1
                result = second
        raise LLMError("unreachable")

    async def _call(
        self,
        messages: list[dict[str, str]],
        want_json: bool,
        max_tokens: int,
        temperature: float,
        parent_step: int | None,
    ) -> LLMResult:
        prompt_repr = json.dumps(messages, ensure_ascii=False)
        async with self.tracer.step(
            "llm_call", tool="chat", input=prompt_repr, parent=parent_step
        ) as rec:
            rec.model = f"hosted:{self.model}"
            store = get_replay_store()
            if store is not None:
                recorded = store.lookup(self.agent, "chat", prompt_repr)
                rec.output = recorded
                return LLMResult(recorded, 0, 0, 0.0, rec.model)

            payload: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            seed = llm_seed()
            if seed is not None:
                # with temperature 0 a fixed seed makes repeated runs comparable on
                # providers that sample anyway (Ollama, OpenAI-compatible APIs)
                payload["seed"] = seed
            if want_json:
                payload["response_format"] = {"type": "json_object"}
            for tpm_attempt in range(3):
                resp = await self.tools.post_json(
                    "/fetch",
                    {
                        "url": f"{self.base_url}/chat/completions",
                        "kind": "llm",
                        "run_id": self.run_id,
                        "agent": self.agent,
                        "llm_payload": payload,
                    },
                )
                status = resp.get("status", 200)
                if status == 429 and tpm_attempt < 2:
                    body_str = str(resp.get("body") or "")
                    # Retry only short per-minute TPM resets (ms or <=35s), never daily TPD (m/h)
                    m = re.search(r"try again in (\d+(?:\.\d+)?)(ms|s)\b", body_str)
                    if m:
                        raw_s = float(m.group(1)) / (1000.0 if m.group(2) == "ms" else 1.0)
                        wait_s = min(raw_s + 1.0, 35.0)
                        log.warning(
                            "429 TPM limit on %s, sleeping %.1fs before retry", self.model, wait_s
                        )
                        await asyncio.sleep(wait_s)
                        continue
                break
            if status >= 400:
                msg = f"provider returned {status}: {resp.get('body')!r}"
                raise LLMError(msg[:500])
            body = json.loads(resp["body"]) if isinstance(resp["body"], str) else resp["body"]
            text = body["choices"][0]["message"]["content"] or ""
            usage = body.get("usage") or {}
            t_in = int(usage.get("prompt_tokens", 0))
            t_out = int(usage.get("completion_tokens", 0))
            cost = price_usd(self.model, t_in, t_out)
            rec.output, rec.tokens_in, rec.tokens_out, rec.cost_usd = text, t_in, t_out, cost
            return LLMResult(text, t_in, t_out, cost, rec.model)


async def complete_json(agent: str, run_id: str | None, system: str, user: str) -> dict[str, Any]:
    """Convenience wrapper for one-off JSON calls."""
    res = await LLMClient(agent, run_id).complete(system, user, json_mode=True)
    parsed: dict[str, Any] = res.parsed
    return parsed
