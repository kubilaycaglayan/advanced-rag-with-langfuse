"""Replay v2.33 UI traces in a warmed, loopback-only copy of the normal API."""
import argparse
import json
import runpy
import threading
import time
from pathlib import Path

import uvicorn

from app.pipelines.resolver import resolve
from scripts.distillation.benchmark import warm_pipeline


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--port", type=int, default=18139)
    args, _ = parser.parse_known_args()
    run = resolve("v2.33", json.loads(args.settings.read_text()) if args.settings else {})
    warm_pipeline(run)
    # Skip the production startup hook, which would start a second queue worker.
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=args.port,
                            lifespan="off", log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("Benchmark API failed to start")
            time.sleep(0.05)
        runpy.run_path("docs/latency-improvements/runners/v2.33-ttft.py", run_name="__main__")
    finally:
        server.should_exit = True
        thread.join()


if __name__ == "__main__":
    main()
