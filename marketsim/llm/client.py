from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)


def _strip_think_and_fences(raw: str) -> str:
    txt = _THINK_RE.sub("", raw or "")
    if "<think>" in txt.lower():
        idx = txt.lower().rfind("</think>")
        txt = txt[idx + 8 :] if idx != -1 else txt.split("<think>", 1)[0]
    txt = txt.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def extract_json_object(raw: str) -> Optional[dict]:
    cleaned = _strip_think_and_fences(raw)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = _JSON_OBJ_RE.search(cleaned)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model_fast: str
    model_workhorse: str
    model_frontier: str
    min_interval_sec: float = 8.0
    max_concurrency: int = 1
    timeout_sec: float = 22.0
    event_only: bool = True
    max_calls_session: int = 80
    max_tokens_session: int = 80_000

    @classmethod
    def from_env(cls) -> "LLMConfig":
        base_url = (os.getenv("MARKETSIM_LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "http://localhost:11434/v1").rstrip("/")
        api_key = (os.getenv("MARKETSIM_LLM_API_KEY") or os.getenv("OMNIROUTE_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
        default_m = (os.getenv("MARKETSIM_LLM_MODEL") or os.getenv("OPENAI_MODEL") or "").strip()
        eo_raw = os.getenv("MARKETSIM_LLM_EVENT_ONLY", "true").strip().lower()
        return cls(
            base_url=base_url,
            api_key=api_key,
            model_fast=os.getenv("MARKETSIM_MODEL_FAST", default_m).strip(),
            model_workhorse=os.getenv("MARKETSIM_MODEL_WORKHORSE", default_m).strip(),
            model_frontier=os.getenv("MARKETSIM_MODEL_FRONTIER", default_m).strip(),
            min_interval_sec=max(1.0, float(os.getenv("MARKETSIM_LLM_MIN_INTERVAL_SEC", "8.0"))),
            max_concurrency=max(1, min(4, int(os.getenv("MARKETSIM_LLM_MAX_CONCURRENCY", "1")))),
            timeout_sec=max(5.0, float(os.getenv("MARKETSIM_LLM_TIMEOUT_SEC", "22"))),
            event_only=eo_raw not in {"0", "false", "no", "off"},
            max_calls_session=max(0, int(os.getenv("MARKETSIM_LLM_MAX_CALLS", "80"))),
            max_tokens_session=max(0, int(os.getenv("MARKETSIM_LLM_MAX_TOKENS", "80000"))),
        )


class OpenAICompatClient:
    """3-tier async OpenAI-compatible router with 429 backoff, tier failover & token tracking."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self._client = httpx.AsyncClient(timeout=config.timeout_sec)
        self.calls_ok = 0
        self.calls_err = 0
        self.failovers = 0
        self.est_tokens = 0
        self.budget_calls_used = 0
        self.budget_tokens_used = 0
        self.tier_counts: dict[str, int] = {"fast": 0, "workhorse": 0, "frontier": 0}
        self._tier_cooldown_until: dict[str, float] = {"fast": 0.0, "workhorse": 0.0, "frontier": 0.0}
        self.last_error = ""
        self.last_raw_preview = ""
        self._supports_json_mode = True
        self.last_latency_ms = 0
        self.avg_latency_ms = 0.0
        self.in_flight = 0
        self.discovered_models: list[str] = []

    @property
    def configured(self) -> bool:
        return bool(self.config.base_url and (self.config.api_key or "localhost" in self.config.base_url or "127.0.0.1" in self.config.base_url))

    def model_for_tier(self, tier: str) -> str:
        return self.config.model_fast if tier == "fast" else (self.config.model_workhorse if tier == "workhorse" else self.config.model_frontier)

    def _fallback_chain(self, requested: str) -> list[str]:
        if requested == "frontier":
            return ["frontier", "workhorse", "fast"]
        if requested == "workhorse":
            return ["workhorse", "fast"]
        return ["fast"]

    def budget_exhausted_reason(self) -> str:
        if self.config.max_calls_session > 0 and self.budget_calls_used >= self.config.max_calls_session:
            return f"Call cap hit ({self.budget_calls_used}/{self.config.max_calls_session})"
        if self.config.max_tokens_session > 0 and self.budget_tokens_used >= self.config.max_tokens_session:
            return f"Token cap hit ({self.budget_tokens_used:,}/{self.config.max_tokens_session:,})"
        return ""

    def reset_budget(self) -> None:
        self.budget_calls_used = 0
        self.budget_tokens_used = 0
        if "cap hit" in self.last_error.lower():
            self.last_error = ""

    def configure(
        self, base_url: Optional[str] = None, api_key: Optional[str] = None,
        model_fast: Optional[str] = None, model_workhorse: Optional[str] = None,
        model_frontier: Optional[str] = None, min_interval_sec: Optional[float] = None,
        max_concurrency: Optional[int] = None, event_only: Optional[bool] = None,
        max_calls_session: Optional[int] = None, max_tokens_session: Optional[int] = None,
        save_env: bool = False,
    ) -> None:
        if base_url and base_url.strip():
            self.config.base_url = base_url.strip().rstrip("/")
        if api_key and api_key.strip():
            self.config.api_key = api_key.strip()
        if model_fast and model_fast.strip():
            self.config.model_fast = model_fast.strip()
        if model_workhorse and model_workhorse.strip():
            self.config.model_workhorse = model_workhorse.strip()
        if model_frontier and model_frontier.strip():
            self.config.model_frontier = model_frontier.strip()
        if min_interval_sec is not None:
            self.config.min_interval_sec = max(1.0, float(min_interval_sec))
        if max_concurrency is not None:
            self.config.max_concurrency = max(1, min(4, int(max_concurrency)))
        if event_only is not None:
            self.config.event_only = bool(event_only)
        if max_calls_session is not None:
            self.config.max_calls_session = max(0, int(max_calls_session))
        if max_tokens_session is not None:
            self.config.max_tokens_session = max(0, int(max_tokens_session))
        self.last_error = ""
        if save_env:
            def _clean_env(val: str) -> str:
                return str(val).replace("\r", "").replace("\n", "").strip()
            env_path = Path(__file__).resolve().parent.parent.parent / ".env"
            lines = [
                f"MARKETSIM_LLM_BASE_URL={_clean_env(self.config.base_url)}",
                f"MARKETSIM_LLM_API_KEY={_clean_env(self.config.api_key)}",
                f"MARKETSIM_MODEL_FAST={_clean_env(self.config.model_fast)}",
                f"MARKETSIM_MODEL_WORKHORSE={_clean_env(self.config.model_workhorse)}",
                f"MARKETSIM_MODEL_FRONTIER={_clean_env(self.config.model_frontier)}",
                f"MARKETSIM_LLM_MIN_INTERVAL_SEC={self.config.min_interval_sec}",
                f"MARKETSIM_LLM_MAX_CONCURRENCY={self.config.max_concurrency}",
                f"MARKETSIM_LLM_EVENT_ONLY={str(self.config.event_only).lower()}",
                f"MARKETSIM_LLM_MAX_CALLS={self.config.max_calls_session}",
                f"MARKETSIM_LLM_MAX_TOKENS={self.config.max_tokens_session}",
            ]
            env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    async def probe_models(self) -> list[str]:
        headers = {"Authorization": f"Bearer {self.config.api_key}"} if self.config.api_key else {}
        try:
            resp = await self._client.get(f"{self.config.base_url}/models", headers=headers, timeout=8.0)
            if resp.status_code >= 400:
                self.last_error = f"Probe HTTP {resp.status_code}"
                return []
            data = resp.json().get("data", [])
            ids = sorted({str(item.get("id")) for item in data if item.get("id")})
            self.discovered_models = ids[:80]
            self.last_error = ""
            return self.discovered_models
        except Exception as exc:
            self.last_error = f"Probe failed: {type(exc).__name__}"
            return []

    async def complete_json(self, system_prompt: str, user_prompt: str, tier: str = "workhorse", max_tokens: int = 700) -> tuple[Optional[dict], str]:
        if not self.configured:
            return None, self.model_for_tier(tier)
        reason = self.budget_exhausted_reason()
        if reason:
            self.last_error = reason
            return None, self.model_for_tier(tier)

        now = time.monotonic()
        chain = self._fallback_chain(tier)
        tried_models: set[str] = set()

        for idx, t in enumerate(chain):
            if now < self._tier_cooldown_until.get(t, 0.0):
                continue
            model = self.model_for_tier(t)
            if model in tried_models:
                continue
            tried_models.add(model)
            if idx > 0:
                self.failovers += 1

            url = f"{self.config.base_url}/chat/completions"
            headers = {"Content-Type": "application/json"}
            if self.config.api_key:
                headers["Authorization"] = f"Bearer {self.config.api_key}"
            payload = {
                "model": model,
                "temperature": 0.78 if t == "fast" else 0.55,
                "max_tokens": max(max_tokens, 500),
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            }
            if self._supports_json_mode:
                payload["response_format"] = {"type": "json_object"}
            t0 = time.perf_counter()
            self.in_flight += 1
            self.budget_calls_used += 1
            try:
                resp = await self._client.post(url, headers=headers, json=payload)
                # Graceful fallback if provider/model rejects response_format.
                if resp.status_code == 400 and self._supports_json_mode and "response_format" in (resp.text or "").lower():
                    self._supports_json_mode = False
                    payload.pop("response_format", None)
                    resp = await self._client.post(url, headers=headers, json=payload)
                elapsed = int((time.perf_counter() - t0) * 1000)
                self.last_latency_ms = elapsed
                if resp.status_code == 429:
                    self._tier_cooldown_until[t] = time.monotonic() + 18.0
                    self.calls_err += 1
                    self.last_error = f"429 backoff ({model})"
                    continue
                if resp.status_code >= 400:
                    self.calls_err += 1
                    self.last_error = f"HTTP {resp.status_code} ({model})"
                    continue
                data = resp.json()
                usage = data.get("usage") or {}
                used_tok = int(usage.get("total_tokens") or (len(system_prompt) + len(user_prompt)) // 4 + 120)
                self.est_tokens += used_tok
                self.budget_tokens_used += used_tok
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                content = msg.get("content") or ""
                self.last_raw_preview = content[:160]
                parsed = extract_json_object(content)
                if parsed is None:
                    # Try recovering JSON if model placed it at the end of reasoning_content.
                    rc = msg.get("reasoning_content") or msg.get("reasoning") or ""
                    if rc:
                        parsed = extract_json_object(rc)
                if parsed is None:
                    self.calls_err += 1
                    fr = choice.get("finish_reason", "")
                    if not content.strip() and fr == "length":
                        self.last_error = f"Truncated in reasoning ({model})"
                    else:
                        self.last_error = f"Non-JSON ({model}, fr={fr})"
                    continue
                self.calls_ok += 1
                self.tier_counts[t] = self.tier_counts.get(t, 0) + 1
                self.last_error = ""
                n = self.calls_ok
                self.avg_latency_ms = ((self.avg_latency_ms * (n - 1)) + elapsed) / n
                return parsed, model
            except Exception as exc:
                self.calls_err += 1
                self.last_error = f"{type(exc).__name__} ({model})"
            finally:
                self.in_flight = max(0, self.in_flight - 1)
        return None, self.model_for_tier(tier)

    def status_dict(self) -> dict:
        return {
            "configured": self.configured,
            "base_url": self.config.base_url,
            "model_fast": self.config.model_fast,
            "model_workhorse": self.config.model_workhorse,
            "model_frontier": self.config.model_frontier,
            "min_interval_sec": self.config.min_interval_sec,
            "max_concurrency": self.config.max_concurrency,
            "event_only": self.config.event_only,
            "max_calls_session": self.config.max_calls_session,
            "max_tokens_session": self.config.max_tokens_session,
            "budget_calls_used": self.budget_calls_used,
            "budget_tokens_used": self.budget_tokens_used,
            "budget_paused": bool(self.budget_exhausted_reason()),
            "calls_ok": self.calls_ok,
            "calls_err": self.calls_err,
            "failovers": self.failovers,
            "est_tokens": self.est_tokens,
            "est_cost_usd": round(self.est_tokens * 0.0000012, 4),
            "tier_counts": dict(self.tier_counts),
            "in_flight": self.in_flight,
            "last_latency_ms": self.last_latency_ms,
            "avg_latency_ms": int(round(self.avg_latency_ms)),
            "last_error": self.last_error,
            "last_raw_preview": self.last_raw_preview,
            "discovered_models": self.discovered_models,
        }

    async def aclose(self) -> None:
        await self._client.aclose()
