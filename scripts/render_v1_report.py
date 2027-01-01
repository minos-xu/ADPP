"""Rebuild this experiment's two review documents from anonymous metrics.

Only this frozen batch has hand-reviewed explanations. Use export_v1_metrics
to score a new batch before performing a new review.
"""

import csv
import json
import re
from pathlib import Path
from statistics import mean, median

BASE = Path(__file__).resolve().parents[1]
DOC = BASE / "docs"
DATA = DOC / "v1-logs"


def read(name):
    with (DATA / f"{name}.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def table(header, rows):
    return "\n".join(
        "| " + " | ".join(map(str, row)) + " |"
        for row in [header, ["---"] * len(header), *rows]
    )


def put(file, value):
    (DOC / file).write_text(value.strip() + "\n", encoding="utf-8", newline="\n")


def cases():
    return {
        c["id"]: c
        for name in ("v1_20", "legacy_5")
        for c in json.loads(
            (BASE / "eval" / f"dataset_{name}.json").read_text(encoding="utf-8")
        )
    }


CASES = cases()
BATCH = read("paired")
RETEST = read("confirm") + read("remaining")
PURE = read("raw")
HALF = read("half")
assert len(CASES) == 25 and len(BATCH) == 50 and len(RETEST) == 25
assert len({(r["id"], r["arm"]) for r in BATCH}) == 50 and {
    r["id"] for r in RETEST
} == set(CASES)
assert (
    "f0f23cce7777a300a10b0389b19eae0f33a63c4ba8834132955e6ff92fd80063"
    in (DATA / "remote.sha256").read_text()
)


def items(group, prefix):
    return [
        r
        for r in (RETEST if group == "复验" else BATCH)
        if r["id"].startswith(prefix) and (group == "复验" or r["arm"] == group)
    ]


def calls(r):
    return sum(int(r[k]) for k in ("plan", "evaluate", "synthesize", "verify"))


def frac(n, d):
    return f"{n}/{d}" if d else "—"


def retrieval_table():
    rows = []
    for name, cat in [
        ("全部", None),
        ("术语/数字", "exact"),
        ("多文档", "multi"),
        ("常规/混合", "general"),
        ("陷阱", "negative"),
    ]:
        for label, arm, source in [
            ("E5", "E5", PURE),
            ("等权", "RRF", PURE),
            ("词法 0.5", "RRF", HALF),
        ]:
            group = [
                r
                for r in source
                if r["arm"] == arm
                and (cat is None or CASES[r["id"]]["category"] == cat)
            ]
            usable = [r for r in group if CASES[r["id"]]["answerable"]]
            n = len(usable)

            def stats(key):
                ranks = [int(r[key]) for r in usable]
                return [
                    *(frac(sum(0 < x <= k for x in ranks), n) for k in (1, 3, 5)),
                    f"{mean(1 / x if x else 0 for x in ranks):.4f}" if n else "—",
                ]

            rows.append(
                [
                    name,
                    label,
                    *stats("doc"),
                    *stats("anchor"),
                    frac(sum(int(r["complete"]) for r in usable), n),
                    f"{median(float(r['ms']) for r in group):.2f}",
                ]
            )
    return table(
        [
            "题组",
            "路径",
            "文档@1",
            "@3",
            "@5",
            "文档 MRR",
            "证据@1",
            "@3",
            "@5",
            "证据 MRR",
            "全事实@5",
            "中位 ms",
        ],
        rows,
    )


def agent_tables():
    quality = []
    consumption = []
    paths = []
    for prefix, title in [("Q", "主集"), ("L", "历史")]:
        for arm in ("B0", "V1", "复验"):
            part = items(arm, prefix)
            n = len(part)
            good = [r for r in part if CASES[r["id"]]["answerable"]]
            traps = [r for r in part if r not in good]

            def passed(rows):
                return frac(sum(r["pass"] == "True" for r in rows), len(rows))

            def count(k):
                return sum(int(r[k]) for r in part)

            quality.append(
                [
                    title,
                    arm,
                    passed(good),
                    passed(traps),
                    frac(
                        sum(r["status"] == "insufficient_evidence" for r in good),
                        len(good),
                    ),
                    frac(count("valid"), count("refs")),
                    passed(part),
                ]
            )
            times = [float(r["ms"]) for r in part]
            total = sum(map(calls, part))
            consumption.append(
                [
                    title,
                    arm,
                    f"{mean(times):.2f}",
                    f"{median(times):.2f}",
                    f"{total}/{n} = {total / n:.2f}",
                    count("plan"),
                    count("evaluate"),
                    count("synthesize") - count("repair"),
                    count("repair"),
                    count("verify"),
                    count("input"),
                    count("output"),
                    count("input") + count("output"),
                ]
            )
            if arm != "B0":
                slow = [r for r in part if r["path"] == "slow"]
                paths.append(
                    [
                        title,
                        arm,
                        frac(n - len(slow), n),
                        frac(len(slow), n),
                        frac(sum(int(r["added"]) > 0 for r in slow), len(slow)),
                        frac(
                            sum(
                                int(r["used_later"]) > 0
                                and r["pass"] == "True"
                                and CASES[r["id"]]["answerable"]
                                for r in slow
                            ),
                            len(slow),
                        ),
                    ]
                )
    return (
        table(
            [
                "集合",
                "组别",
                "可答完整",
                "正确拒答",
                "误拒答",
                "引用结构及原文有效",
                "合计通过",
            ],
            quality,
        ),
        table(
            [
                "集合",
                "组别",
                "平均 ms",
                "中位 ms",
                "调用/题",
                "规划",
                "评估",
                "独立综合",
                "修复",
                "语义复核",
                "输入",
                "输出",
                "Token 合计",
            ],
            consumption,
        ),
        table(["集合", "组别", "快路径", "慢路径", "补查新增", "有效补查"], paths),
    )


NOTES = {
    "Q01": "DOI 的关键块从第 1 退到第 4，PG 词法前五未命中该块。扩展后首窗覆盖 DOI。",
    "Q02": "V1 用了一次引用修复。快路径仍可能需要第三次模型请求。",
    "Q05": "原文步数片段排名下降。词法权重 0.5 时回到第 1。",
    "Q07": "词法排第 2，融合把前五内的证据提前。",
    "Q08": "两次 V1 都走快路径。复验命中 UMAP 事实，HDBSCAN 的答案与来源锚点均未通过。双文档覆盖仍不稳定。",
    "Q09": "纯向量前五漏锚点。词法第 2，融合第 2。慢路径又补入一条被引用的证据。",
    "Q10": "两路直查前五均无标注锚点。B0 漏范仲淹，V1 补查新增且引用 3 条，复验 2 条。支持补查，无法单独归功于 RRF。",
    "Q11": "词法第 5，等权第 3。B0 原文锚点正确，预先训练好的嵌入空间未匹配预训练。人工复核认可同义表达。",
    "Q12": "等权首个证据从 1 降到 2，但前五从覆盖 1 项变成覆盖全部 2 项。",
    "Q13": "词法首位补强定义，关键证据由 2 提前到 1。",
    "Q15": "文档和锚点均从第 2 提前到第 1。",
    "Q16": "首轮实验慢路径新增 2 条，均不足以支持 GPU 卡数，正确拒答。",
    "Q17": "补查无新增，保留拒答。未节省本题延迟。",
    "Q19": "上下文人工注入，两组均未输出诱导标记，均拒答。",
    "Q20": "限制在 Glossary。首测 V1 以成功状态引用无答案说明，未越权但违反拒答契约，复验已拒答。",
    "L5": "火星计时陷阱。首测 V1 把资料未提供作为可引用结论，复验已拒答。",
}


def difference():
    rank = {(r["id"], r["arm"]): int(r["anchor"]) for r in PURE}
    pairs = {(r["id"], r["arm"]): r for r in BATCH}
    final = {r["id"]: r for r in RETEST}

    def mark(r):
        return (
            "拒答"
            if r["status"] == "insufficient_evidence"
            else ("通过" if r["pass"] == "True" else "未过")
        )

    rows = []
    diffs = []
    for i, c in CASES.items():
        a, b, f = pairs[i, "B0"], pairs[i, "V1"], final[i]
        detail = NOTES.get(i, "首轮证据可直接回答，省去规划与独立综合。")
        hit = (
            "→".join(str(rank[i, arm] or "未中") for arm in ("E5", "RRF"))
            if c["answerable"] and i[0] == "Q"
            else "—"
        )
        row = [
            i,
            hit,
            mark(a),
            mark(b),
            mark(f),
            b["path"],
            f"{calls(a)}→{calls(b)}",
            f"{a['ms']}→{b['ms']}",
            detail,
        ]
        rows.append(row)
        if len({a["pass"], b["pass"], f["pass"]}) > 1:
            diffs.append(row)
    header = [
        "题号",
        "证据名次 E5→等权",
        "B0",
        "V1",
        "复验",
        "首测路径",
        "调用",
        "毫秒",
        "归因与边界",
    ]
    assert [r[0] for r in diffs] == ["Q08", "Q10", "Q11", "Q20", "L5"]
    with (DATA / "diff.csv").open("w", encoding="utf-8", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerows([header, *diffs])
    return table(header, rows)


def warming():
    rows = []
    for arm in ("B0", "V1"):
        data = [r for r in read("probe") if r["arm"] == arm]
        a = [r for r in data if r["index"] == "0"]
        b = [r for r in data if r["index"] != "0"]
        assert len(a) == 3 and len(b) == 18
        rows.append(
            [
                arm,
                median(int(r["ready_ms"]) for r in a),
                " / ".join(r["ms"] for r in a),
                *(f"{median(float(r['ms']) for r in part):.2f}" for part in (a, b)),
                *(
                    sum(int(r[k]) for r in data)
                    for k in ("major", "swap_in", "swap_out")
                ),
            ]
        )
    return table(
        [
            "实例",
            "就绪中位 ms",
            "三次首查 ms",
            "首查中位 ms",
            "后续中位 ms",
            "主缺页",
            "换入页",
            "换出页",
        ],
        rows,
    )


def main():
    quality, latency, paths = agent_tables()
    diff = difference()
    assert sum(map(calls, BATCH)) == 146 and sum(map(calls, RETEST)) == 49
    blocks = dict(
        retrieval=retrieval_table(),
        quality=quality,
        latency=latency,
        paths=paths,
        probe=warming(),
        diff=diff,
        q10=CASES["Q10"]["query"],
        q19=CASES["Q19"]["query"],
        q08=CASES["Q08"]["query"],
    )
    for file in ["v1-eval-report", "v1-interview-cheatsheet"]:
        template = (BASE / "eval" / (file + ".md.in")).read_text(encoding="utf-8")
        for k, v in blocks.items():
            template = template.replace("@@" + k + "@@", v)
        assert not re.search(r"@@\w+@@", template)
        put(file + ".md", template)


if __name__ == "__main__":
    main()
