# ADPP 简历技术证据

ADPP 是一个面向 Python 后端和 AI 应用开发实习的文档处理平台。登录用户提交 PDF、DOCX 或 Markdown 后，独立 Worker 提取文本、调用 OpenAI 兼容接口并保存结构化结果，客户端轮询查询状态与历史。

技术栈为 Python 3.10–3.12、FastAPI、Pydantic、JWT、SQLModel / SQLAlchemy、PostgreSQL、Alembic、Redis、Celery、httpx、pypdf、python-docx、Pytest、uv 和 Docker Compose。

## 可以陈述的实现与证据

| 技术点 | 源码与关键函数 | 可复验证据 |
| --- | --- | --- |
| 认证与用户隔离 | `backend/app/api/deps.py::get_current_user`，`backend/app/document_crud.py::get_owned_document`、`get_owned_task` | JWT 注册登录、不同用户的详情/下载/删除/任务查询被拒绝。见 `test_owner_scope_pagination_and_unauthenticated` 与容器 HTTP 演示。 |
| 数据关系与迁移 | `backend/app/models.py::Document`、`ProcessingTask`，Alembic `ab1204e5f670` | User 到 Document、Document 到 ProcessingTask 均为一对多。外键、索引和 JSONB 可从迁移检查，`alembic check` 无漂移。 |
| 文件管理 | `backend/app/services/documents.py::save_upload`、`storage_path`，`backend/app/services/parsing.py::parse_document` | UUID 文件名、大小/格式校验、DOCX 包检查和文本截断。测试包含真实 PDF/DOCX/Markdown 字节、损坏文件、大文件、提交失败清理。 |
| 异步任务 | `backend/app/services/processing.py::create_document`、`_queue_committed_task`，`backend/app/core/celery_app.py::publish_processing_task` | 先提交 PostgreSQL 再投递 Redis。Mock 模型容器演示使用真正的独立 Celery Worker，异步解析并保存结果。 |
| 状态、历史和重试 | `backend/app/worker.py::claim_document`、`_schedule_retry`，`transition_task`、`retry_document` | 行锁与重试序号阻止重复领取和过期结果覆盖。覆盖 pending/running/succeeded/failed、重试上限、手动重提与历史。 |
| DeepSeek 兼容适配 | `backend/app/services/llm.py::summarize_document`，`backend/app/document_schemas.py::DocumentSummary`、`ProcessingResult` | 以真实协议形状的 Mock 验证 JSON mode、非思考、HTTP 错误、截断和用量。三份合成 PDF、DOCX、Markdown 通过真实 DeepSeek Flash，Pydantic 校验后写入 PostgreSQL。模型响应、Worker 收件和数据库对照记录见 [报告](REAL_LLM_VALIDATION.md)。 |
| 付费验收控制 | `backend/app/services/llm.py::_reserve_validation_request`，`backend/tests/integration/validate_deepseek.py` | 共享卷排他槽位限制同一轮至多 6 次 HTTP 请求，并发回归验证超额拒发，预检不会触发模型请求。 |
| 可复现部署与测试 | `compose.mvp.yml`、`compose.mvp.mock.yml`、`compose.mvp.validation.yml`，`backend/scripts/test-phase1.sh` | PostgreSQL、Redis、API、独立 Worker 和共享卷可运行。Python 3.10、3.12 各 98 项通过，约 92% 覆盖。测试前检查专用库标记。 |

## 简历示例

- 基于 FastAPI 与 SQLModel 构建多用户文档处理 API，复用 JWT 认证，按所有者限制文档与任务访问，支持三种文件格式的上传、解析及下载。
- 用 Redis 和 Celery 执行异步处理，PostgreSQL 保存任务状态、历史和结构化结果，通过行锁及重试序号防止重复任务覆盖，并支持失败后的有限重试与手动重提。
- 实现 OpenAI 兼容 HTTP 客户端和 Pydantic 输出验证；用独立 Celery Worker 跑通三种合成文件的真实 DeepSeek Flash 处理，并在两个 Python 版本各通过 98 个自动化测试。

本轮真实验收为三个短合成样本，三次调用均返回成功。现有实验没有测量 QPS、并发容量、生产可用性、真实模型质量或 Worker 崩溃后的自动恢复。

## 面试问题

1. 已用 UUID，为什么还要在任务查询中联查 Document 的 owner_id？
2. 上传成功但数据库提交失败、或者提交成功但 Redis 入队失败，文件与任务分别是什么状态？
3. Celery 重新投递时，行锁和 attempt 检查各解决什么问题？Worker 崩溃后仍可能发生什么？
4. 自动重试和手动重提为什么分别保留或新建任务记录？哪些错误不应该重试？
5. DeepSeek 返回合法 JSON 但字段不符合 Schema，或者 finish_reason 为 length，Worker 应如何处理？
6. 为什么结果与 token 元数据写在已有 JSONB？如何证明已落库，而不是只知道 Celery 返回成功？
7. Compose 中为什么 API 与 Worker 要挂载同一个文件卷？测试清理为什么不会碰开发数据？
8. 一次超时也占一个付费槽位的原因是什么？如果槽位存在但未写完响应证据，应如何描述本轮消费？

源码阅读顺序见 [第五课起的学习文档](learning/README.md)。
