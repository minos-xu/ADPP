# ADPP MVP 交付记录

> 后续已完成三种合成文档的真实 DeepSeek 验收，见 [真实验收报告](REAL_LLM_VALIDATION.md)。本文件保留原 MVP 阶段的验证记录。

验证日期 2026-11-29。官方基础 Commit `a727535488542228dc19b13f217a104ad317c122`。从现有工作区继续，保留第一阶段改动、官方认证和 Item 测试、Hello 路由及独立 study 副本。

## 功能与验证

| 项目 | 证据 |
| --- | --- |
| JWT 注册、登录与所有者隔离 | 从注册获取 JWT 的接口测试覆盖所有文档查询、下载、删除、历史和任务访问。用户 B 对用户 A 的资源收到 404。 |
| 三类文件上传与存储 | PDF、DOCX、Markdown 的真实文件字节通过测试。覆盖扩展名、签名、编码、超限、破损、数据库提交失败时的清理。 |
| SQLModel 和 Alembic | Document、ProcessingTask、外键、状态约束、分页索引、JSONB 结果。测试库全链迁移至 `ab1204e5f670`，`alembic check` 无漂移。 |
| Redis、Celery 和任务历史 | 入队前验证记录已提交。测试覆盖四种状态、重复或过期消息、入队失败、临时错误和重试上限。手动重试保留旧任务。 |
| OpenAI 兼容接口 | HTTP 请求结构、认证头、输出 Schema、截断信息、未配置、无效 JSON、超时和错误分类都经 Mock 测试。 |
| 真实付费模型 | 此阶段的演示使用本地 Mock。后续兼容验证与实际调用状态见 [DeepSeek 验收记录](REAL_LLM_VALIDATION.md)。 |

## 运行与测试

从零运行、环境变量和 API 路径见 [项目 README](../README.md)。模块、API/Celery/LLM 调用关系、Mermaid 系统架构、处理流程、ER 图和学习路线见 [学习文档](learning/README.md)。

| 验证 | 命令或方式 | 实际结果 |
| --- | --- | --- |
| Python 3.12 | 在 `backend` 运行 `POSTGRES_PORT=55437 bash scripts/test-phase1.sh` | 87 通过、0 失败、0 跳过；含 60 个原有用例和 27 个新增用例，约 92% 覆盖率。 |
| Python 3.10 | 用 uv 安装 3.10.20 到项目的忽略目录。以独立 `UV_PROJECT_ENVIRONMENT`、显式 `UV_PYTHON` 和 `POSTGRES_DB=adpp_compat310` 执行同一脚本。 | 实际 Python 3.10.20，87 通过、0 失败、0 跳过；约 92% 覆盖率。 |
| 数据库护栏 | 用无标记的开发库名称和不可用端口直接执行 `python -m pytest -q tests/crud/test_user.py` | 预期 exit 4，提示使用专用测试入口；代码在连接前拒绝。 |
| 新迁移 | `POSTGRES_PORT=55437 POSTGRES_DB=ai_document_processing_mvp_test alembic check` | PostgreSQL 报告无新 upgrade operations。 |
| 静态检查 | `ruff check backend/app backend/tests`、`ruff format --check backend/app backend/tests`、`mypy --config-file backend/pyproject.toml backend/app`、`ty check --python .venv/bin/python backend/app` | 通过。 |

测试使用 MVP Compose 的新 PostgreSQL 卷和有标记的 `*_mvp_test` 测试数据库。旧的开发库和第一阶段数据库不参与测试清理。邮件发送在 Pytest 中被拦截。保留一条依赖 TestClient 的弃用提示。

## 容器端到端证据

本机官方 uv 镜像层下载持续停顿。使用已下载的公开 uv 二进制和锁定依赖作为 BuildKit 的本地上下文，以同一个 Dockerfile 离线构建。构建未传入代理环境变量或运行密钥。以下是本机验证命令，其中 bundle 包含 uv、uvx 和 uv-cache：

```bash
docker build --network=none --build-context "uv_dist=$bundle" -f backend/Dockerfile -t adpp-mvp-backend:local .
docker compose -f compose.mvp.yml -f compose.mvp.mock.yml up -d --no-build --wait --wait-timeout 70
docker compose -f compose.mvp.yml -f compose.mvp.mock.yml ps -a
docker compose -f compose.mvp.yml exec -T backend alembic current
(cd backend && ../.venv/bin/python -m tests.integration.smoke_mvp)
```

API、PostgreSQL、Redis、本地模拟模型健康；迁移服务退出码为 0，容器内 Alembic 当前版本为 ab1204e5f670 (head)，Worker 独立运行。Swagger 与 OpenAPI 正常。

实际 HTTP 验收注册并登录两个临时用户，分别上传 PDF、DOCX 和两份 Markdown。真实 Redis 和 Celery 运送任务，独立 Worker 从共享卷提取文本，向本地 HTTP Mock 发起 Chat Completions 请求。四个文档均验收成功，包含一次 429 自动重试和一次 400 永久失败后手动重提。已验证 JSONB 结果、历史记录、附件下载、跨用户 404、文件删除，然后清理本次创建的临时用户和文档。未执行真实付费模型验收。

## 本轮新增和修改

| 文件 | 用途 |
| --- | --- |
| `backend/app/models.py` | 新增 Document 和 ProcessingTask、状态约束、外键和索引。 |
| `backend/app/alembic/versions/ab1204e5f670_add_documents_and_processing_tasks.py` | 在此前 Alembic head 上创建业务表。 |
| `backend/app/document_crud.py` | 所有者条件、分页查询、任务更新使用的行锁。 |
| `backend/app/document_schemas.py` | API 响应、任务状态、模型返回和结果元数据校验。 |
| `backend/app/api/routes/documents.py` | 上传、列表、详情、下载、删除、历史和手动重提。 |
| `backend/app/api/routes/tasks.py` | 只查询当前用户拥有的任务。 |
| `backend/app/api/main.py` | 将两个新 Router 注册到已有 API Router。 |
| `backend/app/services/__init__.py` | 标记业务服务包。 |
| `backend/app/services/documents.py` | 安全文件名、类型与大小校验、写入和补偿删除。 |
| `backend/app/services/parsing.py` | PDF、DOCX、Markdown 文本提取与输入上限。 |
| `backend/app/services/llm.py` | OpenAI 兼容 HTTP、响应校验、可重试错误分类。 |
| `backend/app/services/processing.py` | 文档与任务事务、提交后发布、状态转换、手动重试。 |
| `backend/app/core/config.py` | 存储、Redis、模型配置与上限。 |
| `backend/app/core/celery_app.py` | Celery Broker、序列化、时间限制和消息发布入口。 |
| `backend/app/worker.py` | 独立消费、状态领取、解析、模型调用、结果落库和退避重试。 |
| `backend/pyproject.toml`、`uv.lock` | 声明 3.10–3.12，锁定 Celery 5.7.0、pypdf 6.21.4 和 python-docx 1.2.0。 |
| `backend/scripts/test-phase1.sh` | 只创建独立有标记的本地测试库并迁移。 |
| `backend/tests/conftest.py` | 校验实际连接的数据库，在初始化与清理前拒绝误用；测试拦截邮件发送。 |
| `backend/tests/api/routes/test_documents.py` | 权限、文件、CRUD、状态、重试和保存结果回归。 |
| `backend/tests/services/test_llm.py` | Mock 模型接口、响应结构和失败分类。 |
| `backend/tests/utils/documents.py` | 动态生成有文本的 PDF 和带正文、表格的 DOCX。 |
| `backend/tests/integration/mock_provider.py` | 只用于演示的 HTTP 模型替身，提供成功、429 和 400 响应。 |
| `backend/tests/integration/smoke_mvp.py` | 用真实 HTTP 验证 Compose 与独立 Worker。 |
| `compose.mvp.yml` | 独立 PostgreSQL、Redis、迁移、API、Worker 和共享文件卷。 |
| `compose.mvp.mock.yml` | 可选的 Mock 模型服务，Worker 仅调用测试替身。 |
| `backend/Dockerfile` | 现有官方基础镜像与 uv 构建，添加共用的非 root 用户和可选离线依赖来源。 |
| `.dockerignore`、`.gitignore` | 构建排除密钥、缓存和运行文件，Git 忽略存储目录。 |
| `.env.example` | 新增无真实密钥的模型、上传和端口配置。 |
| `README.md` | 项目说明、快速启动、本机开发、配置、API、测试及边界。 |
| `docs/MVP_AUDIT.md` | 官方模板和 Folio 许可证与源码审计、Python 版本取舍。 |
| `docs/learning/README.md` | 架构、流程、ER 图和第五课起的源码学习路线。 |
| `docs/MVP_DELIVERY.md` | 本轮变更和可复验证据。 |

## 可用于简历的技术点

- 基于 FastAPI 与 SQLModel 实现文档管理，沿用 JWT 认证，通过 owner_id 约束文档和任务查询。
- 使用 Redis + Celery 执行 PDF、DOCX、Markdown 的异步解析，PostgreSQL 持久化任务状态、重试次数、历史和结构化结果。
- 实现 OpenAI 兼容 HTTP 调用和 Pydantic 输出验证，使用 Mock 测试失败分类、截断和重试。
- 用 Alembic 管理数据库演进，编写 27 个业务和模型回归用例，联合保留的 60 个原有用例验证。
- 适合描述已实现的工作流与验证结果。未进行吞吐、并发容量、真实模型输出质量或生产可用性测量。

## 剩余边界

需要真实模型密钥和支持 JSON mode 的模型进行供应商手动验收。Worker 进程中断后可能留下待人工恢复的状态，账户删除或文件系统故障可能遗留本地文件。未引入 OCR、分布式任务恢复、RAG 或自动孤立文件清理。
