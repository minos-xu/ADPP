# 从第五课开始读 ADPP

先用 [README](../../README.md) 启动本机 Mock 演示。拿到一个 document_id 和 task_id 后，按下面顺序对照源码、Swagger 和受保护的测试库。

## 模块与架构

```mermaid
flowchart LR
    U[Swagger 或 HTTP 客户端] --> A[FastAPI Router 与 JWT]
    A --> S[文档提交与存储服务]
    S --> D[(PostgreSQL)]
    S --> V[(共享文档卷)]
    S --> R[(Redis Broker)]
    R --> W[Celery Worker]
    W --> V
    W --> L[OpenAI 兼容服务或 Mock]
    W --> D
    A --> D
```

| 部分 | 代码 |
| --- | --- |
| API | `app/api/routes/documents.py` 和 `tasks.py` 解析 HTTP、调用原有 CurrentUser 和 SessionDep |
| 数据访问 | `app/document_crud.py` 封装所有者查询、分页和 Worker 的行锁查询 |
| 业务 | `app/services/processing.py` 处理提交、状态流转、手动重试、删除补偿 |
| 文件与模型 | `app/services/documents.py` 验证写盘，`parsing.py` 提取文本，`llm.py` 发请求并校验返回值 |
| 异步与基础设施 | `app/core/celery_app.py` 发布消息，`app/worker.py` 消费和有限重试，Compose 提供数据库、Broker 和共享文件卷 |

## 实际流程

```mermaid
sequenceDiagram
    participant C as 客户端
    participant A as FastAPI
    participant P as PostgreSQL
    participant R as Redis
    participant W as Celery Worker
    participant M as 模型服务
    C->>A: multipart 上传 + Bearer JWT
    A->>A: 验证扩展名和内容并写文件
    A->>P: 提交 Document 与 pending ProcessingTask
    A->>R: 投递 task id 与 attempt
    A-->>C: 202 和两个 ID
    R->>W: 交付消息
    W->>P: 锁文档，检查 pending 与 attempt，置 running
    W->>W: 读取共享文件并提取文本
    W->>M: Chat Completions
    alt 结果有效
        M-->>W: JSON
        W->>P: 保存 result_json 与 succeeded
    else 临时失败且还有次数
        W->>P: pending 与增加 retry_count
        W->>R: 延时投递下一次
    else 永久失败或用尽次数
        W->>P: 保存错误与 failed
    end
    C->>A: 按 task id 查询
    A->>P: JOIN Document 并检查 owner_id
    A-->>C: 返回当前状态或结果
```

## 表关系

```mermaid
erDiagram
    USER ||--o{ DOCUMENT : owns
    DOCUMENT ||--o{ PROCESSING_TASK : "has history"
    USER {
        UUID id PK
        string email
        string hashed_password
    }
    DOCUMENT {
        UUID id PK
        UUID owner_id FK
        string filename
        string storage_key UK
        string content_type
        int file_size
        string status
        datetime created_at
        datetime updated_at
    }
    PROCESSING_TASK {
        UUID id PK
        UUID document_id FK
        UUID celery_task_id UK
        string status
        int retry_count
        string error_message
        jsonb result_json
        datetime created_at
        datetime started_at
        datetime completed_at
    }
```

数据库外键负责关系和级联，复合索引服务于按所有者或文档排序的查询。没有额外的结果表，成功结果跟随各自任务保存在 JSONB。

## 学习路线

5. **Document 与 owner_id**。先读 `app/models.py` 的 `Document` 和迁移 `ab1204e5f670_add_documents_and_processing_tasks.py`，再用两个账户尝试同一个 URL。读 `app/api/deps.py::get_current_user`、`get_owned_document` 与 `get_owned_task`，解释 UUID 为什么不能代替鉴权。
6. **上传与提交**。跟踪 `upload_document → create_document → save_upload`。画出文件验证、磁盘写入、`flush` 和 `commit` 的顺序。用坏扩展名、伪造 MIME、大文件做练习，对照请求失败后测试目录为什么为空。
7. **文件解析**。跟踪 `parse_document`、`_pdf_text`、`_docx_text`、`_markdown_text` 和 `_bounded_text`。用一个有表格的 DOCX 和一个损坏的 PDF 比较失败位置。
8. **Redis 和 Celery**。跟踪 `publish_processing_task → process_document → claim_document`，观察独立 Worker 收到的 task UUID 与 attempt。对照 Redis 的消息和 PostgreSQL 的状态分别服务于哪个环节。
9. **LLM 服务**。读 `summarize_document` 和 `DocumentSummary`，跟踪 JSON 内容如何从 HTTP 响应进入类型校验，再保存到 `ProcessingResult`。先跑 Mock，试验空内容、无效 JSON 和超时。
10. **事务、任务状态和重试**。读 `lock_processing_pair`、`transition_task`、`_schedule_retry` 与 `retry_document`。解释为什么自动重试延用同一记录，手动重试创建新历史，以及为什么先 commit 再投递。
11. **完整验收**。运行 `tests/api/routes/test_documents.py` 相关断言和 Mock 容器集成。说明在 Worker 崩溃或文件删除失败时，哪些状态能够证明，哪些需要人工处理。
