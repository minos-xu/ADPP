# MVP 开工审计

MVP 开工时，仓库检出官方模板的 a727535488542228dc19b13f217a104ad317c122，HEAD 分离。进入时已有第一阶段环境、锁文件、Docker、CI 和文档配置，以及用户练习的 Hello 路由。保留这些改动和官方原有测试。adpp/study 是独立学习副本。

检查了 FastAPI 入口、API Router、Settings、SQLModel、CRUD、JWT 依赖、Session、Alembic 和 Compose。已有 User/Item、注册、登录、用户权限和官方测试；缺少文档模型、存储、解析、异步处理、LLM 及处理历史。原 Pytest fixture 会删除 User/Item，必须先加保护。MVP 新增模型、迁移、文档与任务路由、存储和解析服务、Celery worker、LLM 服务、专用测试和后端 Compose。

## 参考

- [FastAPI 官方模板固定 Commit](https://github.com/fastapi/full-stack-fastapi-template/commit/a727535488542228dc19b13f217a104ad317c122)（MIT）。复用官方认证、配置、Session、SQLModel 与 Alembic，保留原 LICENSE。
- [Folio 657e21f](https://github.com/idkhgxyy/fastapi_starter/tree/657e21f0f2d691784d88f99ad295a530634b0110)（MIT）。审阅 LICENSE、app/api/routers/rag.py、app/utils/file_parser.py、app/models/document.py、app/worker/tasks.py。参考文件类型分派、owner 范围查询、保存后交给 worker 的概念。业务代码独立编写，原始文件放本地，独立任务记录提供历史，PostgreSQL 持有状态。Folio 的向量库、SSE、费用治理和广泛异常重试超出范围。

## 发布许可证复核

- 固定版本的 FastAPI 官方模板和 Folio 均为 MIT。根目录 [LICENSE](../LICENSE) 保留 Sebastián Ramírez 的原始版权与许可文本，并列出采用 MIT 的 ADPP 新增代码。
- 对照了 Folio 固定版本的 RAG 路由、文件解析器、Document 模型和 Worker 与 ADPP 对应实现。源码抽查未发现成段复制。Folio 原作者及许可信息见 [Folio LICENSE](https://github.com/idkhgxyy/fastapi_starter/blob/657e21f0f2d691784d88f99ad295a530634b0110/LICENSE)。
- 核查了本机 Python 包的发布元数据和 npm 注册表中 47 个直接前端依赖的锁定版本。FastAPI、SQLModel、Alembic、Pydantic 和 python-docx 使用 MIT，Celery、httpx 和 pypdf 使用 BSD-3-Clause，psycopg 及 psycopg-binary 使用 LGPL-3.0-only。部分传递依赖为 LGPL 或 MPL，前端直接依赖为 MIT、Apache-2.0、BSD-2-Clause、ISC 或 MIT/Apache-2.0 双许可。依赖通过锁文件安装，保留其各自许可。仓库交付源码和 Compose 配置。

## Python 下限

官方固定 Commit 声明 >=3.10。源码在运行时使用 str | None 等联合类型，并直接在 isinstance 中使用 list | str。锁定的 FastAPI 0.136.3、Starlette 1.3.1、SQLModel 0.0.38、pydantic-settings 2.14.1、Alembic 1.18.4、psycopg 3.3.4、Pytest 9.0.3 元数据均要求 >=3.10。Pydantic 2.13.4 本身支持 3.9。迁就 3.9 会涉及模板和依赖降级，因此项目目标下限是 3.10，以实际锁定/安装/测试结果为准；现有开发环境与容器仍使用 3.12。

最低版本已实测。uv 在独立 Python 3.10.20 环境安装锁定依赖，全部 87 个用例通过，另在 agent-ADPP 的 Python 3.12.14 上通过同一套件。详见交付记录。
