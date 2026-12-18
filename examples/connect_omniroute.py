"""Connect MarketSim v4 live LLM personas to OmniRoute / OpenAI / Ollama."""
import os
import httpx

BASE = "http://127.0.0.1:8787"
payload = {
    "base_url": os.getenv("OMNIROUTE_BASE_URL", "https://atlas-oracle.taila132ca.ts.net/v1"),
    "api_key": os.getenv("OMNIROUTE_API_KEY", ""),  # Supply via env var — never commit keys!
    "model_fast": os.getenv("MODEL_FAST", "atlas-main-v5"),
    "model_workhorse": os.getenv("MODEL_WORKHORSE", "atlas-main-v5"),
    "model_frontier": os.getenv("MODEL_FRONTIER", "atlas-main-v5"),
    "min_interval_sec": 1.8,
    "max_concurrency": 2,
    "enabled": True,
}
print(httpx.post(f"{BASE}/api/llm/config", json=payload, timeout=10.0).json())
