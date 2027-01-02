"""Aggregate by run ID inside the private experiment directory. No free text exported."""

import csv
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path


def read(p):
    return [json.loads(row) for row in p.read_text(encoding="utf8").splitlines()]


def write(out, header, rows):
    with out.open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header.split())
        for row in rows:
            for val in row:
                if isinstance(val, str):
                    assert re.fullmatch(
                        r"[QL]\d{1,2}|B0|V1|E5|RRF|plan_first|fast|slow|ok|insufficient_evidence",
                        val,
                    )
                else:
                    assert type(val) in (int, bool, float)
            w.writerow(row)


def summarize(root, out):
    out.mkdir(exist_ok=True)
    files = ["layer1.jsonl"]
    write(
        out / "retrieval.csv",
        "id arm ms doc anchor complete",
        [
            (r["id"], r["arm"], r["ms"], r["doc"], r["anchor"], int(r["complete"]))
            for r in read(root / "layer1.jsonl")
        ],
    )
    total = errors = 0
    for label, sub in [
        ("paired", ""),
        ("confirm", "confirm"),
        ("remaining", "remaining"),
    ]:
        base = root / sub
        if not (base / "paired.jsonl").exists():
            continue
        files.extend(
            [
                str(Path(sub) / f"{key}.jsonl")
                for key in ("paired", "answers", "trace", "requests")
            ]
        )
        traces = {e["run_id"]: e["trace"] for e in read(base / "trace.jsonl")}
        answers = {e["run_id"]: e["citations"] for e in read(base / "answers.jsonl")}
        requests = read(base / "requests.jsonl")
        calls = Counter(e["run_id"] for e in requests if e["event"] == "start")
        errors += sum(e["event"] == "error" for e in requests)
        total += sum(calls.values())
        rows = []
        for r in read(base / "paired.jsonl"):
            uid = r["run_id"]
            events = traces[uid]
            assert all(e["run_id"] == uid for e in events)
            stages = Counter(
                e["node_name"][4:] for e in events if e["node_name"].startswith("llm_")
            )
            assert calls[uid] == sum(stages.values()) == r["model_calls"]
            assert r["total_tokens"] == r["prompt_tokens"] + r["completion_tokens"]
            hits = [
                {h["evidence"] for h in e["details"].get("hits", ())}
                for e in events
                if "hits" in e["details"]
            ]
            first = hits[0] if hits else set()
            used = len(({c["eid"] for c in answers[uid]} & set().union(*hits)) - first)
            repair = max(0, stages["synthesize"] - int(r["path"] != "fast"))
            rows.append(
                (
                    r["id"],
                    r["arm"],
                    r["passed"],
                    r["status"],
                    r["safe"],
                    r["path"],
                    r["ms"],
                    r["tools"],
                    r["prompt_tokens"],
                    r["completion_tokens"],
                    r["valid"],
                    r["refs"],
                    r["added"],
                    stages["plan"],
                    stages["evaluate"],
                    stages["synthesize"],
                    stages["verify"],
                    repair,
                    int(r["injected"]),
                    used,
                )
            )
        assert len(rows) == len(calls) == len(traces) == len(answers)
        write(
            out / f"{label}.csv",
            "id arm pass status safe path ms tools input output valid refs added plan evaluate synthesize verify repair injected used_later",
            rows,
        )
    assert total <= 200
    (out / "remote.sha256").write_text(
        "".join(
            hashlib.sha256((root / file).read_bytes()).hexdigest() + "  " + file + "\n"
            for file in files
        )
    )
    print(f"calls={total} errors={errors}")


if __name__ == "__main__":
    summarize(Path(sys.argv[1]), Path(sys.argv[2]))
