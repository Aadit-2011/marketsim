"""Connect MarketSim live LLM personas to OmniRoute / OpenAI / Ollama."""
import os
import httpx

BASE = "http://127.0.0.1:8787"
payload = {
    "base_url": os.getenv("OMNIROUTE_BASE_URL", "http://127.0.0.1:20128/v1"),
    "api_key": os.getenv("OMNIROUTE_API_KEY", ""),  # Supply via env var, never commit keys.
    "model_fast": os.getenv("MODEL_FAST", "gpt-4o-mini"),
    "model_workhorse": os.getenv("MODEL_WORKHORSE", "gpt-4o-mini"),
    "model_frontier": os.getenv("MODEL_FRONTIER", "gpt-4o"),
    "min_interval_sec": 4.0,
    "max_concurrency": 1,
    "enabled": True,
}
print(httpx.post(f"{BASE}/api/llm/config", json=payload, timeout=10.0).json())
