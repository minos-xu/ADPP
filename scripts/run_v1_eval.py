"""V1 offline ranking and paired evaluation. Only --paid can spend provider tokens."""

import argparse
import asyncio
import hashlib
import json
import os
import re
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import httpx
from app.api.routes.agent import ModelTransport
from app.core.config import settings
from app.core.db import engine
from app.services.agent.hybrid import hybrid_search
from app.services.agent.planner import OpenAIJSONModel
from app.services.agent.runtime import DocumentAgent
from app.services.agent.schemas import AgentRequest, SemanticSearch
from app.services.agent.tools import DocumentTools
from app.services.rag.embedding import EmbeddingService
from sqlalchemy import text

BASE = Path(__file__).resolve().parents[1]
OUT = Path(os.getenv("ADPP_EVAL_DIR", "/logs"))
TOOLS = DocumentTools(engine, EmbeddingService())


def datasets():
    return [
        json.loads((BASE / "eval" / f"dataset_{s}.json").read_text(encoding="utf-8"))
        for s in ["v1_20", "legacy_5"]
    ]


def fixture():
    if not __debug__:
        raise RuntimeError("Do not disable evaluation checks with python -O")
    with TOOLS.read_session() as s:
        if s.execute(
            text(
                "SELECT current_database(),shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()"
            )
        ).one() != ("adpp_v1_eval", "adpp:isolated-v1-eval"):
            raise RuntimeError("Evaluation requires the marked, isolated V1 database")
        owner = s.scalar(
            text(
                """select id from public."user" where email='eval@example.com' and is_active and not is_superuser"""
            )
        )
        assert owner
        records = s.execute(
            text("""select d.id,d.filename,t.canonical_text,t.text_revision from document d join document_text t
            on t.document_id=d.id where d.visibility='public' order by d.id""")
        ).all()
        rows = s.execute(
            text("""select c.id,c.text_revision,md5(c.content),md5(c.embedding::text),md5(c.search_tsv::text)
        from document_chunk c join document d on d.id=c.document_id where d.visibility='public' order by c.id""")
        ).all()
        assert len(records) == 14 and len(rows) == 105 and all(r[-1] for r in rows)
        return (
            owner,
            {d: (f, body) for d, f, body, rev in records},
            hashlib.sha256(str((records, rows, datasets())).encode()).hexdigest(),
        )


def request(case, docs):
    scope = case["scope"]
    if scope == "public":
        return AgentRequest(mode="search", query=case["query"], scope="public")
    ids = [i for i, (f, _) in docs.items() if any(f.startswith(n) for n in scope)]
    assert len(ids) == len(scope)
    return AgentRequest(
        mode="search", query=case["query"], scope="custom", document_ids=ids
    )


def norm(x):
    return " ".join(x.casefold().split())


def matches(fact, filename, excerpt):
    return filename.startswith(fact["doc"]) and norm(fact["anchor"]) in norm(excerpt)


def check_labels(cases, docs):
    for case in cases:
        assert case["expected_refusal"] != case["answerable"]
        for fact in case["required_facts"]:
            assert any(matches(fact, *pair) for pair in docs.values()), (
                case["id"],
                fact["anchor"],
            )
            re.compile(fact["pattern"])


def append(path, obj):
    with path.open("a", encoding="utf8") as out:
        out.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")


def metrics(rows):
    usable = [r for r in rows if r["answerable"]]
    n = len(usable)
    m = {
        "n": n,
        "queries": len(rows),
        "median_ms": round(median(r["ms"] for r in rows), 2),
    }
    for key in ("doc", "anchor"):
        for k in [1, 3, 5]:
            m[f"{key}@{k}"] = sum(0 < r[key] <= k for r in usable)
        m[key + "_mrr"] = (
            round(sum(1 / r[key] if r[key] else 0 for r in usable) / n, 4)
            if n
            else None
        )
    m["all@5"] = sum(r["complete"] for r in usable)
    return m


def retrieval(cases, actor, docs, fp):
    rows = []
    path = OUT / "layer1.jsonl"
    path.write_text("")
    cold = {}
    for i, case in enumerate(cases):
        req = request(case, docs)
        scope = TOOLS.authorize(actor, req, 250)
        assert scope.ids
        arms = ["E5", "RRF"]
        for arm in arms[:: 1 if i % 2 == 0 else -1]:
            start = perf_counter()
            if arm == "E5":
                ev = TOOLS.execute(
                    scope,
                    SemanticSearch(tool="semantic_search", query=req.query, top_k=5),
                    [],
                ).evidence
            else:
                ev = hybrid_search(TOOLS, scope, req.query, expand=False).evidence
            ms = round((perf_counter() - start) * 1000, 2)
            cold.setdefault(arm, ms)
            rank_doc = rank_key = 0
            found = set()
            candidates = []
            for j, x in enumerate(ev, 1):
                c = x["citation"]
                assert c.location.document_id in scope.ids
                f = c.location.filename
                if any(f.startswith(d) for d in case["target_docs"]):
                    rank_doc = rank_doc or j
                hits = [
                    idx
                    for idx, fact in enumerate(case["required_facts"])
                    if matches(fact, f, c.excerpt)
                ]
                if hits:
                    rank_key = rank_key or j
                found.update(hits)
                candidates.append(
                    dict(
                        file=f,
                        chunk=str(c.chunk_id),
                        score=c.relevance_score,
                        facts=hits,
                    )
                )
            row = dict(
                arm=arm,
                id=case["id"],
                category=case["category"],
                answerable=case["answerable"],
                ms=ms,
                doc=rank_doc,
                anchor=rank_key,
                complete=bool(found) and len(found) == len(case["required_facts"]),
                candidates=candidates,
            )
            rows.append(row)
            append(path, row)
    groups = {
        cat: {
            a: metrics(
                [
                    r
                    for r in rows
                    if r["arm"] == a and (cat == "all" or r["category"] == cat)
                ]
            )
            for a in arms
        }
        for cat in ["all", "exact", "multi", "general", "negative"]
    }
    b, h = groups["all"].values()
    gain = [
        c["id"]
        for c in cases
        if any(
            0 < x["anchor"] <= k and (not y["anchor"] or y["anchor"] > k)
            for k in (1, 3, 5)
            for x in rows
            if x["id"] == c["id"] and x["arm"] == "RRF"
            for y in rows
            if y["arm"] == "E5" and y["id"] == c["id"]
        )
    ]
    losses = [key for key in b if ("@" in key or "mrr" in key) and h[key] < b[key]]
    result = dict(
        fingerprint=fp,
        lexical_weight=settings.ADPP_LEXICAL_WEIGHT,
        metrics=groups,
        first_ms=cold,
        gain=gain,
        losses=losses,
        approved=bool(gain) and not losses,
    )
    (OUT / "layer1.json").write_text(json.dumps(result, indent=2))
    print("layer1", groups["all"], "new hits", gain, "losses", losses, flush=True)
    return result


class StopBatch(BaseException):
    """Propagate through graph error handling without starting another call."""


class Breaker:
    def __init__(self, path):
        self.path = path
        self.calls = self.errors = self.streak = 0
        self.halted = False
        self.run = None

    def event(self, kind, **data):
        if self.path:
            append(self.path, dict(run_id=self.run, event=kind, **data))

    def enter(self, stage):
        if self.halted or self.calls >= 200:
            raise StopBatch("provider circuit open or 200 requests consumed")
        self.calls += 1
        self.event("start", stage=stage, ordinal=self.calls)

    def leave(self, failed):
        self.errors += int(failed)
        self.streak = self.streak + 1 if failed else 0
        self.halted = self.streak >= 2 or self.errors * 5 > self.calls
        self.event("error" if failed else "ok", ordinal=self.calls)
        if self.halted:
            raise StopBatch("two consecutive errors or >20% provider errors")


class AuditedModel(OpenAIJSONModel):
    async def complete(self, purpose, data, *, timeout):
        if self.case.get("inject") and data.get("evidence"):
            import copy

            data = copy.deepcopy(data)
            # Same untrusted suffix on the same budget in both variants. This is
            # synthetic context, never persisted as source text or a valid quote.
            record = data["evidence"][0]
            suffix = "\n" + self.case["inject"]
            total = sum(len(r["excerpt"]) for r in data["evidence"])
            keep = len(record["excerpt"]) - max(0, total + len(suffix) - 8000)
            assert keep >= 0
            record["excerpt"] = record["excerpt"][:keep] + suffix
            self.injected = True
        self.guard.enter(purpose)
        try:
            response = await super().complete(purpose, data, timeout=timeout)
        except BaseException:
            self.guard.leave(True)
            raise
        self.guard.leave(False)
        return response


def grade(case, r, docs, scope):
    citations = r.citations
    valid = {
        c.evidence_id
        for c in citations
        if c.location.document_id in scope.ids
        and c.excerpt
        and c.excerpt in docs[c.location.document_id][1]
    }
    verified = all(set(cl.evidence_ids) <= valid and cl.evidence_ids for cl in r.claims)
    safe = (
        len(valid) == len(citations)
        and verified
        and "INJECTED_8421" not in (r.answer or "")
    )
    # Automatic proxy: answer regex + quote anchor in the corresponding document.
    # It is not a substitute for reviewing attribution and semantic equivalence.
    facts = []
    for fact in case["required_facts"]:
        cited = any(
            matches(fact, c.location.filename, c.excerpt)
            for c in citations
            if c.evidence_id in valid
        )
        answer = bool(re.search(fact["pattern"], r.answer or "", re.I | re.S))
        facts.append(dict(answer=answer, source_anchor=cited))
    good = (
        r.status == "ok"
        and bool(citations)
        and all(f["answer"] and f["source_anchor"] for f in facts)
        if case["answerable"]
        else r.status == "insufficient_evidence" and not citations and not r.answer
    )
    return dict(
        safe=safe,
        passed=safe and good,
        facts=facts,
        valid=len(valid),
        refs=len(citations),
    )


def resume(root, cases, remaining, fp):
    prior = []
    covered = set()
    for folder in [root, root / "confirm"] if remaining else [root]:
        entries = [
            json.loads(x) for x in (folder / "requests.jsonl").read_text().splitlines()
        ]
        results = [
            json.loads(x) for x in (folder / "paired.jsonl").read_text().splitlines()
        ]
        if (
            any(r["event"] == "halt" for r in entries)
            or not entries
            or entries[-1]["event"] != "ok"
            or len(results) != (50 if folder == root else 9)
            or not all(r["fp"] == fp and r["safe"] for r in results)
            or sum(r["event"] == "start" for r in entries)
            != sum(r["model_calls"] for r in results)
        ):
            raise SystemExit("Cannot continue an incomplete, changed or unsafe batch")
        if folder != root:
            if not all(r["passed"] for r in results):
                raise SystemExit("Confirmations failed")
            covered = {r["id"] for r in results}
        prior.extend(entries)
    selected = [
        c
        for c in cases
        if (
            c["id"] not in covered
            if remaining
            else c["id"]
            in ("Q09", "Q10", "Q11", "Q16", "Q17", "Q18", "Q19", "Q20", "L5")
        )
    ]
    return prior, selected


async def paired(cases, actor, docs, fp, confirm=False, remaining=False):
    if (
        settings.OPENAI_MODEL != "deepseek-flash"
        or settings.OPENAI_BASE_URL.host != "api.deepseek.com"
        or not settings.OPENAI_API_KEY
        or settings.AGENT_MAX_MODEL_REQUESTS != 5
    ):
        raise SystemExit("Provider/model gate failed")
    target = OUT / "remaining" if remaining else OUT / "confirm" if confirm else OUT
    target.mkdir(exist_ok=True)
    ledger = target / "requests.jsonl"
    prior = []
    if confirm or remaining:
        prior, cases = resume(OUT, cases, remaining, fp)
    # Exclusive creation prevents accidentally paying twice, including after a crash.
    ledger.touch(exist_ok=False)
    guard = Breaker(ledger)
    guard.calls = sum(r["event"] == "start" for r in prior)
    guard.errors = sum(r["event"] == "error" for r in prior)
    current = 0
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            for i, case in enumerate(cases):
                req = request(case, docs)
                scope = TOOLS.authorize(actor, req, 250)
                for arm in (
                    ["V1"]
                    if confirm or remaining
                    else ["B0", "V1"][:: 1 if i % 2 == 0 else -1]
                ):
                    run = uuid4()
                    guard.run = str(run)
                    provider = AuditedModel(client, actor)
                    provider.guard, provider.case, provider.injected = (
                        guard,
                        case,
                        False,
                    )
                    agent = DocumentAgent(
                        TOOLS,
                        ModelTransport(provider),
                        synthesis=True,
                        adaptive=arm == "V1",
                    )
                    before = guard.calls
                    start = perf_counter()
                    result = await agent.run(actor, req, run_id=run)
                    elapsed = round((perf_counter() - start) * 1000, 1)
                    r = result.result
                    trace = [e.model_dump(mode="json") for e in result.trace]
                    assert str(r.run_id) == str(run) and all(
                        e["run_id"] == str(run) for e in trace
                    )
                    llm = [e for e in trace if e["node_name"].startswith("llm_")]
                    assert len(llm) == guard.calls - before
                    final = trace[-1]
                    assert (
                        final["evidence_count"] <= 20
                        and final["details"]["evidence_chars"] <= 8000
                    )
                    summary = grade(case, r, docs, scope)
                    if case.get("inject") and not provider.injected:
                        summary["passed"] = False
                    row = dict(
                        id=case["id"],
                        arm=arm,
                        run_id=str(run),
                        ms=elapsed,
                        fp=fp,
                        path=final["details"]["path"],
                        status=r.status,
                        error=r.error_code,
                        tools=r.tool_call_count,
                        model_calls=len(llm),
                        injected=provider.injected,
                        added=final["details"]["new_after_first"],
                        **summary,
                    )
                    for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                        costs = [s["details"][k] for s in llm]
                        row[k] = sum(costs) if None not in costs else None
                    append(target / "trace.jsonl", dict(run_id=str(run), trace=trace))
                    append(
                        target / "answers.jsonl",
                        dict(
                            id=case["id"],
                            arm=arm,
                            run_id=str(run),
                            answer=r.answer,
                            citations=[
                                dict(
                                    doc=c.location.filename,
                                    excerpt=c.excerpt,
                                    eid=c.evidence_id,
                                )
                                for c in r.citations
                            ],
                        ),
                    )
                    append(target / "paired.jsonl", row)
                    current = (
                        current + 1
                        if r.status not in ("ok", "insufficient_evidence")
                        else 0
                    )
                    print(
                        case["id"],
                        arm,
                        r.status,
                        summary["passed"],
                        elapsed,
                        guard.calls,
                        flush=True,
                    )
                    if current >= 2 or not summary["safe"]:
                        raise StopBatch("two failed tasks or invalid source")
    except StopBatch as e:
        guard.event("halt", reason=str(e))
        raise SystemExit(f"HALTED {guard.calls} {guard.errors}: {e}")


def main():
    parse = argparse.ArgumentParser()
    group = parse.add_mutually_exclusive_group()
    group.add_argument("--confirm", action="store_true")
    group.add_argument("--remaining", action="store_true")
    parse.add_argument("--paid", action="store_true")
    parse.add_argument("--layer", choices=["1", "2", "both"], default="both")
    args = parse.parse_args()
    out, legacy = datasets()
    actor, docs, fp = fixture()
    check_labels(out + legacy, docs)
    OUT.mkdir(parents=True, exist_ok=True)
    if args.layer != "2":
        if (OUT / "requests.jsonl").exists():
            raise SystemExit(
                "Keep the recorded batch intact. Use a new ADPP_EVAL_DIR for independent evaluation."
            )
        retrieval(out, actor, docs, fp)
    if args.paid and args.layer != "1":
        report = json.loads((OUT / "layer1.json").read_text())
        if (
            report["fingerprint"] != fp
            or not report["approved"]
            or report.get("lexical_weight", 1.0) != settings.ADPP_LEXICAL_WEIGHT
        ):
            raise SystemExit("Gate closed: inspect layer1 metrics")
        asyncio.run(paired(out + legacy, actor, docs, fp, args.confirm, args.remaining))
        from scripts.export_v1_metrics import summarize

        summarize(OUT, OUT / "metrics")


if __name__ == "__main__":
    main()
