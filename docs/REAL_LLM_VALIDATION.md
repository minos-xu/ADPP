# DeepSeek 接入与验收记录

**状态**　PDF、DOCX、Markdown 三份合成文档已通过真实 DeepSeek 端到端验收，确认结构化结果持久化。

## 环境与接入

- 验收记录基于 FastAPI 模板 Commit `a727535488542228dc19b13f217a104ad317c122` 上的 ADPP MVP。
- 开发环境 `agent-ADPP` CPython 3.12.14。最低兼容版本已用 CPython 3.10.20 回归。应用镜像使用 Python 3.12，依赖沿用 uv 锁文件。
- Docker Compose v5.7.0。真实验收配置使用独立项目名 `adpp-deepseek-<UUID>` 和回环端口 8002、55439、56382；数据库、Redis 和文档卷均与常驻 Mock 栈分开。
- `Settings.OPENAI_API_KEY` 是 `SecretStr`，容器从项目根 `.env` 获得环境变量。客户端用 Bearer 头，将 `OPENAI_BASE_URL` 去尾斜杠后拼接 `/chat/completions`，并传递 `OPENAI_MODEL`。验收目标为官方 `https://api.deepseek.com/chat/completions`，计划模型为 `deepseek-flash`，实际服务模型以响应 `model` 为准。[官方快速开始](https://api-docs.deepseek.com/)
- 复用 httpx，默认请求超时 25 秒，禁跟随重定向。对 DeepSeek 官方域名使用可关闭的非思考模式；通用 OpenAI 兼容服务不接收该专有字段。[Thinking Mode](https://api-docs.deepseek.com/guides/thinking_mode/)
- JSON Output 显式启用，Prompt 带结构示例并要求将文档当作数据、只提取文档中可证实的信息。按 `DocumentSummary` 验证，再把提供方返回的 model、finish reason、可用 token 用量及输入长度随结果持久化到原 `ProcessingTask.result_json`。历史行的新增字段可为空；Alembic 不需要新迁移。[JSON Output](https://api-docs.deepseek.com/guides/json_mode/) · [响应结构与用量](https://api-docs.deepseek.com/api/create-chat-completion/)
- 400/422、401、402、空文、无效 JSON、Schema 不匹配及 token 截断明确失败。408、429、5xx、超时和连接错误沿用既有临时失败重试；对外错误不包含供应商原始响应或请求头。[DeepSeek 错误码](https://api-docs.deepseek.com/quick_start/error_codes/)

## 真实验收结果

2026-11-29 16:35（北京时间），本轮 UUID `5a3e15f7-21b7-4230-a7b1-a93a1106eff9`。使用用户批准的最多 6 次请求额度。验收栈只加载 `compose.mvp.yml` 和 `compose.mvp.validation.yml`，没有 Mock Provider。模型响应 `model` 均为 `deepseek-flash`，`finish_reason` 均为 `stop`。

| 文件 | document_id | task_id | Worker 开始 → 完成（北京时间） | 提取字符 | 最终状态 |
| --- | --- | --- | --- | --- | --- |
| `orchard.pdf` | `78bbec82-1237-461b-862f-a01dd5e1c901` | `85f42fd3-a029-437d-86e3-61ca73d71f09` | 16:35:37.619 → 16:35:38.738 | 45，未截断 | succeeded，重试 0 |
| `invoice.docx` | `83ce43f2-602c-4349-b31c-5dd2b6ea097f` | `efc40ffb-498e-45f8-aa38-ade55d0e92a0` | 16:35:40.674 → 16:35:41.723 | 63，未截断 | succeeded，重试 0 |
| `schedule.md` | `64ca96db-34d7-43f7-9556-59ad8e351594` | `d1ae080c-514b-4f1f-9dcd-ebb3a2d36b08` | 16:35:43.774 → 16:35:44.647 | 73，未截断 | succeeded，重试 0 |

三份文档分别用临时账户注册登录，通过真实 HTTP 上传。每个任务均校验到独立 Celery Worker 的收件日志；FastAPI 与 Worker 使用同一个 PostgreSQL 实例和共享文档卷。文件经过 Worker 解析后调用官方 DeepSeek，JSON 通过 Pydantic。用只读 PostgreSQL 查询核对了三条 `ProcessingTask.result_json` 和相关字段，与任务 API 一致；文档历史 API 均包含该结果。验收栈的 Alembic 版本为 `ab1204e5f670 (head)`。

人工对照合成原文，摘要和要点保留了各自的核心事实：

- `orchard.pdf`。Cedar Orchard 周五种下 37 株幼苗。
- `invoice.docx`。Pine Workshop 批准 48 点用品额度；正文和表格中的 council budget 均体现在结果中。
- `schedule.md`。Maple Club 安排 19 场活动，结果保留了审核计划和预订房间两项工作。

Markdown 的实际 `result_json` 示例：

```json
{
  "summary": "The Maple Club scheduled 19 sessions and outlined initial tasks of reviewing plans and booking rooms.",
  "key_points": [
    "The club scheduled 19 sessions.",
    "The club's tasks include reviewing plans.",
    "The club's tasks include booking rooms."
  ],
  "key_information": {
    "document_type": "memo",
    "main_topic": "Maple Club session scheduling and planning tasks"
  },
  "input_characters": 73,
  "input_truncated": false,
  "llm": {
    "model": "deepseek-flash",
    "finish_reason": "stop",
    "usage": {
      "prompt_tokens": 142,
      "completion_tokens": 76,
      "total_tokens": 218,
      "prompt_cache_hit_tokens": 0,
      "prompt_cache_miss_tokens": 142
    }
  }
}
```

完整脱敏证据见本机 `.tools/deepseek-validation/5a3e15f7-21b7-4230-a7b1-a93a1106eff9.json`，含三条实际结果、Worker 和数据库核对信息及逐请求用量。报告只使用自建的合成内容，不包含 JWT、模型密钥或数据库密码。

## 实际请求与费用

| 文件 | 输入 token | 缓存命中 / 未命中 | 输出 token | 合计 token | 估算费用（人民币） |
| --- | ---: | ---: | ---: | ---: | ---: |
| `orchard.pdf` | 135 | 0 / 135 | 56 | 191 | ¥0.000359 |
| `invoice.docx` | 138 | 0 / 138 | 65 | 203 | ¥0.000398 |
| `schedule.md` | 142 | 0 / 142 | 76 | 218 | ¥0.000446 |
| **合计** | **415** | **0 / 415** | **197** | **612** | **¥0.001203** |

槽位记录为 **3 次请求、3 次 HTTP 200、0 次重试**，使用 3/6 个槽位。没有额外模型探活请求。北京时间周日按官方 Flash 空闲时段人民币单价计算，每百万 token 缓存命中输入 ¥0.02、未命中输入 ¥1、输出 ¥4。上表根据接口返回的 usage 计算估算值，实际扣费以账户账单为准。[DeepSeek 官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)

验收栈在执行本轮任务后停止，保留独立数据库、文档卷与证据。没有调用生产项目数据，也没有做模型质量或性能基准。

## 无费用验证

| 检查 | 实际执行 |
| --- | --- |
| Python 3.12.14 | 项目根激活 `agent-ADPP`，在 `backend` 执行 `POSTGRES_PORT=55437 bash scripts/test-phase1.sh "ADPP DeepSeek compatibility"`。98 通过，0 失败，0 跳过，92% 覆盖。 |
| Python 3.10.20 | 独立 uv 环境，显式指定 `UV_PYTHON`，以 `POSTGRES_DB=adpp_compat310 POSTGRES_PORT=55437` 执行同一脚本。98 通过，0 失败，0 跳过，92% 覆盖。 |
| 真实验收后回归 | 使用隔离测试库，模型配置覆盖为回环占位地址。从 `backend` 执行 `POSTGRES_PORT=55437 bash scripts/test-phase1.sh "ADPP after paid validation"`。Python 3.12.14 下 98 通过、0 失败、0 跳过、92% 覆盖，未增加真实模型请求。 |
| 用例总数 | 保留原有 87 项，新增 11 项覆盖响应格式、截断、错误分类、实际用量元数据和并发请求上限。自动化测试使用 Mock 与有标记的专用数据库。 |
| 代码和迁移 | Ruff 检查、格式、mypy、ty、`git diff --check HEAD` 通过；`alembic check` 无新增迁移操作。存在一条上游 TestClient 弃用提示。 |
| 容器镜像 | 复用本地 Python 基础镜像，以 `docker build --network=none --build-context "uv_dist=$bundle" -f backend/Dockerfile -t adpp-mvp-backend:local .` 离线重建。bundle 仅包含本地 uv、uvx 和公开依赖缓存。 |
| 无 Key 独立验收栈 | 使用独立 UUID 项目和强制空 Key 的临时覆盖。预检验证 Worker 经 Redis 响应、API/Worker 共用数据库与文档卷，迁移 head 为 `ab1204e5f670`。合成 Markdown 实际经过 HTTP 上传、Worker 执行，数据库落入缺 Key 的 failed，0 重试、0 槽位。栈已停止，卷保留。 |
| 更新后 Mock 容器回归 | `docker compose -f compose.mvp.yml -f compose.mvp.mock.yml up -d --no-build --wait` 后运行 `python -m tests.integration.smoke_mvp`。PDF、DOCX、Markdown 和手动重试样例四条通过，包含真实 Worker、存储、跨用户限制和 PostgreSQL 持久化。 |

## 本轮改动

| 文件 | 变更 |
| --- | --- |
| `backend/app/core/config.py`、`.env.example` | 非思考、最大输出与验收限额设置，示例使用 DeepSeek 官方地址与空白 Key。 |
| `backend/app/services/llm.py` | DeepSeek JSON 和非思考兼容，错误分类，模型和 token 证据，持久化请求槽位。 |
| `backend/app/document_schemas.py`、`backend/app/worker.py` | 将可选的供应商返回信息写入既有结果 JSONB；旧结果仍可读取。 |
| `compose.mvp.validation.yml` | 独立验收栈的 Worker、存储、端口及费用上限覆盖配置。 |
| `backend/tests/integration/validate_deepseek.py` | 无费用只读预检；显式同意后运行三种文件的真实 HTTP 验收。用只读 PostgreSQL 查询和 Celery 日志交叉核验。 |
| `backend/tests/services/test_llm.py`、`backend/tests/services/test_llm_validation.py` | 保留原有断言，新增 DeepSeek 请求、截断、元数据与并发限额回归。 |
| `README.md`、本报告、`docs/RESUME_TECHNICAL_EVIDENCE.md` | 配置、Worker 重建、演示、边界和面试证据。 |

## 验收边界

本轮真实样本为三份短的合成文档。真实 DeepSeek 成功路径已验收；429、超时、截断和非法输出等路径继续以 Mock 或单元测试覆盖。本轮不据此推断模型在真实数据上的质量、任务吞吐或生产可用性。数据库、文件卷与本机脱敏证据保留供复查。
