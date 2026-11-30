# AI Document Processing Platform

一个基于 FastAPI 的异步文档处理平台。用户登录后上传 PDF、DOCX 或 UTF-8 Markdown，后台提取文本并调用 OpenAI 兼容模型生成摘要、要点与结构化信息。页面演示使用 Swagger，任务通过 API 轮询。

FastAPI 提供认证与文档 API。SQLModel、PostgreSQL 和 Alembic 管理文档、状态及迁移，Redis 将任务交给独立 Celery Worker。Worker 通过共享卷读取文件，经 pypdf 或 python-docx 等解析器提取文本，用 httpx 调用模型，并用 Pydantic 校验结果后写回 PostgreSQL。Docker Compose 编排服务，Pytest 验证回归。

## 系统架构

![ADPP 系统架构图](img/adpp-system-architecture.png)

## 项目结构

![ADPP 项目结构图](img/adpp-project-structure.png)

## 环境配置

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
