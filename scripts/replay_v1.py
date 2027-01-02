"""Offline check of the refusal postprocessor on the original public test answers."""

import json
import sys
from pathlib import Path

from app.services.agent.refusal import no_answer


def replay(root):
    root = Path(root)
    items = {
        r["run_id"]: r
        for r in map(json.loads, (root / "answers.jsonl").read_text().splitlines())
    }
    for row in map(json.loads, (root / "paired.jsonl").read_text().splitlines()):
        if row["arm"] != "V1":
            continue
        original = items[row["run_id"]]["answer"] or ""
        rejected = no_answer(original.splitlines())
        status = "insufficient_evidence" if rejected else row["status"]
        print(row["id"], row["status"], status)


if __name__ == "__main__":
    replay(sys.argv[1])
