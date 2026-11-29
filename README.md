# AI Document Processing Platform

一个基于 FastAPI 的异步文档处理平台。用户登录后上传 PDF、DOCX 或 UTF-8 Markdown，后台提取文本并调用 OpenAI 兼容模型生成摘要、要点与结构化信息。页面演示使用 Swagger，任务通过 API 轮询。

FastAPI 提供认证与文档 API。SQLModel、PostgreSQL 和 Alembic 管理文档、状态及迁移，Redis 将任务交给独立 Celery Worker。Worker 通过共享卷读取文件，经 pypdf 或 python-docx 等解析器提取文本，用 httpx 调用模型，并用 Pydantic 校验结果后写回 PostgreSQL。Docker Compose 编排服务，Pytest 验证回归。

- [架构、流程图、ER 图和第五课学习路线](docs/learning/README.md)
- [源码与参考仓库审计](docs/MVP_AUDIT.md)
- [测试与交付报告](docs/MVP_DELIVERY.md)
- [DeepSeek 验收记录](docs/REAL_LLM_VALIDATION.md) · [简历与面试证据](docs/RESUME_TECHNICAL_EVIDENCE.md)

## 从零启动

需要 Python 3、Docker 和 Docker Compose。以下命令从克隆后的仓库根目录运行，使用本地模拟模型。已有 `.env` 时继续使用现有文件。

```bash
test -f .env || python3 scripts/init-local-env.py
docker compose -f compose.mvp.yml -f compose.mvp.mock.yml up -d --build --wait
docker compose -f compose.mvp.yml -f compose.mvp.mock.yml ps
```

MVP Compose 使用独立的 `adpp-mvp` 项目和 PostgreSQL 数据卷。数据库健康后，`migrate` 一次性运行 Alembic 和管理员初始化。API 与 Worker 等待迁移成功，共享文档卷。浏览器打开 [Swagger](http://127.0.0.1:8000/docs)，OpenAPI 定义位于 [JSON 地址](http://127.0.0.1:8000/api/v1/openapi.json)。远程开发需转发 8000 端口。只有 `compose.mvp.yml` 时，Worker 使用本地 `.env` 中的模型配置。

```bash
docker compose -f compose.mvp.yml -f compose.mvp.mock.yml exec backend alembic current
docker compose -f compose.mvp.yml -f compose.mvp.mock.yml stop
```

环境变量示例见 [配置模板](.env.example)。JWT 和数据库密钥由初始化脚本生成；真实密钥仅填写在本地 `.env`。

| 配置 | 用途与默认值 |
| --- | --- |
| `POSTGRES_*` | 应用数据库连接，容器内由 Compose 指向 `db:5432` |
| `ADPP_API_PORT`、`ADPP_POSTGRES_PORT`、`ADPP_REDIS_PORT` | 本机回环端口 8000、55437、56381 |
| `REDIS_URL` | 本机开发为 `redis://127.0.0.1:56381/0`，容器内为 `redis://redis:6379/0` |
| `DOCUMENT_STORAGE_DIR` | 本机为 `backend/storage`，容器为共享卷 `/data/documents` |
| `MAX_UPLOAD_BYTES` | 默认 10 MiB |
| `PROCESSING_MAX_RETRIES` | 每条任务默认最多自动重试 2 次 |
| `OPENAI_API_KEY`、`OPENAI_MODEL` | 本地设置模型密钥和名称；空配置会让处理任务失败并显示可操作的原因，API 和测试仍可运行 |
| `OPENAI_BASE_URL` | OpenAI 兼容 API 的基地址，常以 `/v1` 结束；Worker 调用 `/chat/completions` |
| `LLM_TIMEOUT`、`LLM_MAX_INPUT_CHARS` | 默认请求超时 25 秒、最多传入前 20,000 字符 |

配置 DeepSeek 等服务时选择支持 Chat Completions JSON mode 的模型。发起真实处理会把文档提取文本传给配置的模型；本机演示可使用下文的 Mock 模型。

## 本机运行与测试

支持 Python 3.10–3.12，需要安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)。从仓库根目录安装锁定依赖、初始化环境和启动 PostgreSQL 与 Redis。API 与 Worker 从 `backend` 启动以加载 `../.env`，并使用同一数据库端口和存储路径。

```bash
test -f .env || python3 scripts/init-local-env.py
uv sync --locked --package app
docker compose -f compose.mvp.yml up -d --wait db redis
cd backend
export POSTGRES_PORT=55437
uv run --locked --package app bash scripts/prestart.sh
uv run --locked --package app uvicorn app.main:app --reload
```

在第二个终端进入同一个 `backend` 目录并启动 Worker。

```bash
export POSTGRES_PORT=55437
uv run --locked --package app celery -A app.core.celery_app:celery_app worker --loglevel=INFO --concurrency=1
```

从 `backend` 运行完整测试。脚本创建独立的有标记测试库，Pytest 在写入和清理前检查数据库名称和标记。

```bash
POSTGRES_PORT=55437 bash scripts/test-phase1.sh "ADPP MVP"
uv run --locked --package app coverage report --fail-under=90
```

## 实际异步演示

完成快速启动并保持 Mock 栈运行后，从仓库根目录运行下列命令。脚本通过真实 HTTP、PostgreSQL、Redis 和独立 Celery Worker 验证全链路，模型请求发往本地测试替身。

```bash
(cd backend && uv run --locked --package app python -m tests.integration.smoke_mvp)
```

脚本通过 HTTP 注册两个随机用户并登录，上传有文本的 PDF、带段落与表格的 DOCX 和 Markdown，校验结果落库、自动与手动重试、跨用户隐藏，以及删除操作。只有模型响应是测试替身。演示完成后可使用快速启动一节的 `stop` 命令停止服务并保留卷。

## DeepSeek 验收

三份合成文档已用 DeepSeek 完成真实端到端验收，结构化结果已在 PostgreSQL 核对。若要复现，在仓库根目录的本地 `.env` 中配置模型。

```dotenv
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-flash
```

`OPENAI_API_KEY` 在本地填入有效 Key。DeepSeek 支持的模型以账户权限和官方文档为准。请求默认使用 DeepSeek 非思考模式；要更改普通开发栈的行为，可设置 `DEEPSEEK_DISABLE_THINKING=false`。付费验收栈强制使用非思考模式和 512 输出 token 上限。[模型与地址](https://api-docs.deepseek.com/) · [非思考模式](https://api-docs.deepseek.com/guides/thinking_mode/)

Mock 演示跑在 8000，使用本地模拟服务。DeepSeek 验收使用端口 8002 和新的 Compose 项目 UUID，单独启动 PostgreSQL、Redis 和 Worker。命令只加载 MVP 与验收配置。先按快速启动构建本地镜像并安装 uv。从仓库根目录创建验收栈。

```bash
export ADPP_VALIDATION_RUN_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
validation_compose=(docker compose -p "adpp-deepseek-$ADPP_VALIDATION_RUN_ID" -f compose.mvp.yml -f compose.mvp.validation.yml)
"${validation_compose[@]}" up -d --no-build --wait

# 只预检数据库、Redis、Worker、共享卷和配置。没有模型请求。
(cd backend && uv run --locked --package app python -m tests.integration.validate_deepseek "$ADPP_VALIDATION_RUN_ID")

# 仅在 ready 为 true 且批准付费后运行。使用三份独立生成的非敏感文档。
(cd backend && uv run --locked --package app python -m tests.integration.validate_deepseek "$ADPP_VALIDATION_RUN_ID" --approve-paid)
"${validation_compose[@]}" stop
```

修改 `.env` 后，用 `"${validation_compose[@]}" up -d --no-build --force-recreate --no-deps worker` 重新创建 Worker，再做一次只读预检。一次验收中只运行上述三文档脚本。每份最多重试一次，同一 UUID 的全局槽位最多 6 次；超时也占槽位。脚本通过真实 HTTP 访问注册、登录、上传、任务查询和历史接口，再核对 Worker 收件日志与数据库结果。证据保存在被忽略的 `.tools/deepseek-validation/<UUID>.json`，数据库卷和合成数据保留供复核。

验收状态、证据和已知边界见 [DeepSeek 验收报告](docs/REAL_LLM_VALIDATION.md)。

## API 使用

1. 在 Swagger 调用 `POST /api/v1/users/signup` 注册账户。
2. 点 **Authorize**，用邮箱做 username 登录；或提交 OAuth2 表单到 `POST /api/v1/login/access-token`。
3. 上传文件并保存响应的 `document_id` 和 `task_id`，再轮询任务查询。

| 方法与路径（均以 `/api/v1` 开头） | 用途 |
| --- | --- |
| `POST /documents/upload` | multipart 字段 `file`，返回 202 及文档、任务 ID |
| `GET /documents?offset=0&limit=20` | 查询当前用户文档，含总数 |
| `GET /documents/{document_id}` | 元数据与最新处理状态 |
| `GET /documents/{document_id}/download` | 受权限检查的附件下载 |
| `DELETE /documents/{document_id}` | 删除文件与记录；执行中返回 409 |
| `GET /tasks/{task_id}` | 轮询 pending、running、succeeded 或 failed；成功可读 `result_json` |
| `GET /documents/{document_id}/history?offset=0&limit=20` | 按新到旧分页查询历史 |
| `POST /documents/{document_id}/retry` | 仅 failed 状态可提交新任务；保留旧记录 |

跨用户访问返回 404。入队失败时业务记录保留，上传响应标记 failed，错误原因可以从任务读取，再明确发起重试。

## 运行边界

- PDF 需要可提取的文本。扫描件、加密 PDF 和 OCR 超出范围。DOCX 处理正文段落与表格，Markdown 按 UTF-8 文本读取。超长输入截断，并将是否截断和输入字符数随结果保存。
- 上传分块写盘并限制写入量。公网环境还需入口层请求体限制和更完整的资源隔离。文档文件由应用持有，直接挂载为静态站点会绕过权限检查。
- PostgreSQL 行锁和重试序号可挡住重复消息的状态覆盖。进程被强制杀死或在提交后、入队前崩溃时，可能遗留 running/pending 记录，需要人工恢复。
- 文件写入和数据库提交之间有补偿清理。数据库删除成功后磁盘删除失败会记录日志，删除账户的模板级联也可能留下文件，均需人工清理。
- Pytest 和常驻 Compose 演示使用 Mock。真实模型验证单独记录；并发吞吐与生产高可用超出本项目验收范围。

## 许可证与来源

ADPP 新增代码采用 MIT，FastAPI 官方模板的原始版权声明保留在 [LICENSE](LICENSE)。项目基于 [FastAPI 官方模板的固定版本](https://github.com/fastapi/full-stack-fastapi-template/commit/a727535488542228dc19b13f217a104ad317c122)，复用其用户管理、JWT、数据库会话和初始迁移。

[Folio 固定版本](https://github.com/idkhgxyy/fastapi_starter/tree/657e21f0f2d691784d88f99ad295a530634b0110) 提供了文件类型分派、按所有者查询和上传后异步处理的设计参考。审计范围和第三方来源详见 [源码与许可证审计](docs/MVP_AUDIT.md)。
