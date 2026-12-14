"""Create synthetic reading fixtures in the isolated Phase 2 Compose project."""

import sys
import time
from io import BytesIO

import httpx
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.core.config import settings

USER_EMAIL = "reader@phase2.example.com"
USER_PASSWORD = "phase2-demo-reader-only"
PUBLIC_EMAIL = "observer@phase2.example.com"
PUBLIC_PASSWORD = "phase2-demo-observer-only"


def paper() -> bytes:
    """Draw a synthetic research handout with a selectable PDF text layer."""
    writer = PdfWriter()

    def add_page(
        lines: list[tuple[int, int, int, str]], page_no: int, diagram: bool = False
    ) -> None:
        page = writer.add_blank_page(width=605, height=735)
        fonts = DictionaryObject()
        for key, font in (("/Title", "/Times-Bold"), ("/Body", "/Times-Roman")):
            fonts[NameObject(key)] = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject(font),
                }
            )
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        drawing = [
            "0.995 0.992 0.977 rg 0 0 605 735 re f",
            "0.18 0.29 0.44 rg 48 680 509 1 re f",
        ]
        if diagram:
            drawing += [
                "0.92 0.94 0.97 rg 49 234 116 104 re f",
                "0.89 0.93 0.97 rg 241 296 150 41 re f",
                "0.93 0.91 0.96 rg 241 234 150 41 re f",
                "0.94 0.95 0.92 rg 456 264 100 48 re f",
                "0.43 0.54 0.68 RG 0.8 w 49 234 116 104 re S 241 296 150 41 re S 241 234 150 41 re S 456 264 100 48 re S",
                "0.20 0.32 0.47 RG 1 w 165 286 m 199 286 l 199 317 l 241 317 l S 199 286 m 199 255 l 241 255 l S 391 317 m 424 317 l 424 290 l 456 290 l S 391 255 m 424 255 l 424 290 l S",
            ]
        drawing.append("0.10 0.13 0.19 rg")
        for x, y, size, text in [*lines, (300, 24, 10, str(page_no))]:
            value = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            font = "Title" if size >= 17 else "Body"
            drawing.append(f"BT /{font} {size} Tf 1 0 0 1 {x} {y} Tm ({value}) Tj ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(drawing).encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    add_page(
        [
            (48, 695, 11, "ADPP RESEARCH LAB  /  SYNTHETIC WORKING PAPER"),
            (48, 636, 27, "A Framework for Reading"),
            (48, 606, 27, "Multi-Source Evidence"),
            (50, 564, 11, "METHODS NOTE   /   DOCUMENT INTELLIGENCE"),
            (49, 521, 18, "1. Methodology"),
            (
                49,
                491,
                14,
                "Reliable document analysis begins by separating observations from",
            ),
            (
                49,
                471,
                14,
                "conclusions. Our framework maps signals to their original sources,",
            ),
            (
                49,
                451,
                14,
                "then checks agreement across two independent evidence channels.",
            ),
            (
                49,
                421,
                14,
                "The first channel identifies relevant passages in the document.",
            ),
            (
                49,
                401,
                14,
                "The second preserves the structural context needed for verification.",
            ),
            (49, 381, 14, "Together, they provide a traceable basis for comparison."),
            (65, 290, 12, "Document"),
            (65, 271, 12, "observations"),
            (253, 312, 12, "Semantic evidence"),
            (253, 250, 12, "Structural context"),
            (467, 289, 12, "Verified"),
            (467, 275, 12, "evidence"),
            (
                60,
                206,
                10,
                "Figure 1. The two evidence channels converge before a conclusion is recorded.",
            ),
            (49, 153, 18, "2. Evaluation"),
            (
                49,
                123,
                14,
                "We compare traceability, reading effort, and support for claims.",
            ),
            (49, 103, 14, "The next page summarizes the evaluation protocol."),
        ],
        1,
        True,
    )
    add_page(
        [
            (48, 695, 11, "ADPP RESEARCH LAB  /  EVALUATION PROTOCOL"),
            (48, 630, 25, "Evaluation protocol"),
            (
                48,
                589,
                14,
                "Reviewers locate the same evidence in three synthetic documents.",
            ),
            (
                48,
                568,
                14,
                "Every supported observation is traced to a document and a page.",
            ),
            (48, 526, 18, "Evidence checklist"),
            (48, 497, 14, "1. Identify the original source."),
            (48, 475, 14, "2. Record the document position."),
            (48, 453, 14, "3. Verify the observation before reporting it."),
        ],
        2,
    )
    add_page(
        [
            (48, 695, 11, "ADPP RESEARCH LAB  /  APPENDIX"),
            (48, 630, 25, "Reading appendix"),
            (48, 589, 14, "Search, validate, and return to the original evidence."),
        ],
        3,
    )
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def docx() -> bytes:
    document = Document()
    document.add_heading("研究方法记录", level=1)
    document.add_paragraph(
        "本记录用于演示如何阅读结构化研究文档。数据与结论均为合成示例。"
    )
    document.add_heading("研究问题", level=2)
    document.add_paragraph("如何在多份文档之间比较证据，并保留各段落所对应的原始信息？")
    document.add_heading("证据采集步骤", level=2)
    document.add_paragraph(
        "先梳理文档结构，再记录观察，最后对照每条证据的来源与上下文。"
    )
    table = document.add_table(rows=3, cols=3)
    for row, values in zip(
        table.rows,
        (
            ("步骤", "目标", "输入"),
            ("整理资料", "定位关键章节", "实验记录、研究手册"),
            ("核验观察", "确认出处和语境", "已授权的原始文档"),
        ),
        strict=True,
    ):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    document.add_heading("下一步", level=2)
    document.add_paragraph("复查证据之间的差异，并在后续的实验记录中补充观测条件。")
    file = BytesIO()
    document.save(file)
    return file.getvalue()


MARKDOWN = """# 实验记录

平台：ADPP Workspace。本文档是用于阅读演示的合成数据。

## 测试目标

- 对照原文中的证据片段和方法说明。
- 在不同文档格式之间切换，保留最近访问位置。
- 核验公开档案与个人研究记录的可访问范围。

## 实验条件

| 项目 | 配置 |
| --- | --- |
| 语料 | 合成研究文档 |
| 数据库 | 独立 PostgreSQL |
| 模型 | 本地 Mock |

## 复查清单

```text
01  打开原文
02  检查证据来源
03  记录真实段落
```

## 结论

证据、原文和阅读位置分别记录，便于后续复查。
"""


def _login(client: httpx.Client, email: str, password: str) -> dict[str, str]:
    token = client.post(
        "/login/access-token", data={"username": email, "password": password}
    )
    token.raise_for_status()
    return {"Authorization": "Bearer " + token.json()["access_token"]}


def _ensure_user(
    client: httpx.Client, email: str, password: str, name: str
) -> dict[str, str]:
    response = client.post(
        "/users/signup", json={"email": email, "password": password, "full_name": name}
    )
    if response.status_code not in {200, 400}:
        response.raise_for_status()
    return _login(client, email, password)


def _upload(
    client: httpx.Client,
    auth: dict[str, str],
    name: str,
    data: bytes,
    scope: str,
) -> str:
    documents = client.get(
        "/documents", headers=auth, params={"scope": scope, "q": name}
    )
    documents.raise_for_status()
    for row in documents.json()["data"]:
        if row["filename"] == name:
            return str(row["id"])
    response = client.post(
        "/documents/upload",
        headers=auth,
        files={"file": (name, data)},
        data={"visibility": scope},
    )
    response.raise_for_status()
    task = response.json()
    for _ in range(80):
        state = client.get(f"/tasks/{task['task_id']}", headers=auth)
        state.raise_for_status()
        if state.json()["status"] == "succeeded":
            return str(task["document_id"])
        if state.json()["status"] == "failed":
            raise RuntimeError(f"Demo fixture failed to process: {name}")
        time.sleep(0.25)
    raise TimeoutError(f"Demo fixture did not finish: {name}")


def main() -> None:
    if (
        settings.POSTGRES_SERVER != "db"
        or settings.POSTGRES_DB != "adpp_phase2_mvp_test"
    ):
        raise SystemExit("Run only inside the isolated Phase 2 Compose project.")
    with httpx.Client(
        base_url="http://backend:8000/api/v1", timeout=10, trust_env=False
    ) as client:
        admin = _login(
            client, settings.FIRST_SUPERUSER, settings.FIRST_SUPERUSER_PASSWORD
        )
        reader = _ensure_user(client, USER_EMAIL, USER_PASSWORD, "林同学")
        _ensure_user(client, PUBLIC_EMAIL, PUBLIC_PASSWORD, "访客研读")
        pdf = _upload(client, reader, "多源证据分析.pdf", paper(), "private")
        alt_pdf = _upload(client, reader, "阅读评估方案.pdf", paper(), "private")
        word = _upload(client, reader, "研究方法记录.docx", docx(), "private")
        md = _upload(client, reader, "实验记录.md", MARKDOWN.encode(), "private")
        _upload(
            client,
            reader,
            "证据复查清单.md",
            "# 证据复查清单\n\n- 核对原文\n- 标记证据\n".encode(),
            "private",
        )
        _upload(
            client,
            admin,
            "实验室知识库指南.md",
            "# 公共知识库指南\n\n本手册为合成演示数据。\n".encode(),
            "public",
        )
        _upload(client, admin, "数据治理规范.pdf", paper(), "public")
        _upload(client, admin, "技术手册.docx", docx(), "public")
        for identifier in (alt_pdf, pdf):
            client.put(
                f"/documents/{identifier}/pin", headers=reader
            ).raise_for_status()
        for identifier in (md, word, pdf):
            client.post(
                f"/documents/{identifier}/open", headers=reader
            ).raise_for_status()
    sys.stdout.write("Isolated reading fixtures ready.\n")


if __name__ == "__main__":
    main()
