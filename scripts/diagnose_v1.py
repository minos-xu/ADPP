"""Offline rank ablation and fresh-client timing. Uses only the marked snapshot."""

import csv
import sys
from time import perf_counter

from app.services.agent.hybrid import allowed, fuse, ranked, windows
from sqlalchemy import select

from scripts.run_v1_eval import TOOLS, datasets, fixture, matches, request


def main():
    actor, docs, _ = fixture()
    cases, _ = datasets()
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(
        "id embedding_ms sql_ms dense lexical equal half expanded facts_before facts_after".split()
    )
    for case in cases:
        if not case["answerable"]:
            continue
        scope = TOOLS.authorize(actor, request(case, docs), 250)
        start = perf_counter()
        vec = TOOLS.embedding.embed_query(case["query"])
        mid = perf_counter()
        key = TOOLS.embedding.model_key
        with TOOLS.read_session(repeatable=True) as session:
            dense, lex = ranked(session, scope, scope.ids, key, vec, case["query"])
            end = perf_counter()
            a = allowed(scope, scope.ids, key, len(vec)).subquery().c
            neighbors = {
                (d, v, s, i): (l, r)
                for d, v, s, i, l, r in session.execute(
                    select(
                        a.document_id,
                        a.text_revision,
                        a.segment_id,
                        a.chunk_index,
                        a.start_offset,
                        a.end_offset,
                    )
                )
            }

        def measure(items):
            first = 0
            found = set()
            for i, (h, score, l, r) in enumerate(items[:5], 1):
                fn, body = docs[h.doc]
                for j, f in enumerate(case["required_facts"]):
                    if matches(f, fn, body[l:r]):
                        first = first or i
                        found.add(j)
            return first, len(found)

        eq = fuse(dense, lex)
        weaker = fuse(dense, lex, weights=(1, 0.5))
        scores = [
            measure([(h, 0, h.start, h.end) for h in arm])
            for arm in (dense, lex, [h for h, s in eq], [h for h, s in weaker])
        ]
        d = measure(windows(eq[:5], neighbors))
        w.writerow(
            [
                case["id"],
                round(1000 * (mid - start), 2),
                round(1000 * (end - mid), 2),
                *[r for r, _ in scores],
                d[0],
                scores[2][1],
                d[1],
            ]
        )


if __name__ == "__main__":
    main()
