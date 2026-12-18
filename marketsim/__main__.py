from __future__ import annotations

import argparse
import os
import threading
import time
import webbrowser

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="MarketSim — Hybrid LOB + Spaced LLM Market Digital Twin")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.getenv("MARKETSIM_PORT", "8787")))
    parser.add_argument("--no-open", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"
    print(f"MarketSim live terminal -> {url}")

    if not args.no_open:
        def _open() -> None:
            time.sleep(0.9)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run("marketsim.server.app:app", host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
