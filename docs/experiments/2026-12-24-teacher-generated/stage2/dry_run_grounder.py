"""CPU-only Pass 3 dry run against the synthetic fixture. No Qdrant or model calls."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.entity_cards.teacher_gate import score_pilot
from app.entity_cards.teacher_ground import ground_cards, load_passages_file
from app.entity_cards.validation import source_inventory

FIXTURE = ROOT / "tests/fixtures/teacher_entity_cards/synthetic.json"


def main() -> int:
    inventory = load_passages_file(FIXTURE)
    payload = json.loads(FIXTURE.read_text())
    grounding = ground_cards(payload["cards"], inventory["sources"])
    report = score_pilot(cards=payload["cards"], sources=source_inventory(payload["passages"]))
    print(json.dumps({
        "total_quotes": grounding["total_quotes"],
        "matched_quotes": grounding["matched_quotes"],
        "ambiguous_quotes": grounding["ambiguous_quotes"],
        "mismatched_quotes": grounding["mismatched_quotes"],
        "quote_match_rate": grounding["quote_match_rate"],
        "gate_passed": report["passed"],
        "per_entity": report["per_entity"],
    }, indent=2))
    return 0 if grounding["quote_match_rate"] >= 0.90 and grounding["ambiguous_quotes"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
