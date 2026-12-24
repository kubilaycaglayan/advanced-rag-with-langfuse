"""Stage 4 hierarchical summary wrapper. Live llama-server calls require --confirm-inference."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.indexing.teacher_summaries import cli

CONFIG = Path(__file__).with_name("config.json")


def main(argv=None) -> int:
    config = json.loads(CONFIG.read_text())
    argv = list(sys.argv[1:] if argv is None else argv)
    defaults = [
        "--llama-server-url", config["llama_server_url"],
        "--model", config["model"],
        "--think", str(config["think"]),
        "--temperature", str(config["temperature"]),
        "--id-slot", str(config["id_slot"]),
        "--slot-filename", config["slot_filename"],
        "--ledger-dir", str(ROOT / config["ledger_dir"]),
        "--output-dir", str(ROOT / config["output_dir"] / "summaries"),
    ]
    return cli(defaults + argv)


if __name__ == "__main__":
    raise SystemExit(main())
