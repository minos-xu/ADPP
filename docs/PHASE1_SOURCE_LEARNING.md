# 第一阶段源码学习清单（A / B / C）

本清单对应官方基础 Commit `a727535488542228dc19b13f217a104ad317c122`。本阶段先掌握同步请求、认证、数据库和测试；无需引入新的架构层。

## A：必须精读并掌握

建议按照下面顺序阅读，并以“能解释一次请求经过哪些函数”为目标。

| 源码 | 必须掌握 | 学习验收标准 |
| --- | --- | --- |
| `backend/app/main.py`、`backend/app/api/main.py` | FastAPI 对象、Router 注册、统一前缀、OpenAPI 地址、环境控制的 private 路由 | 能说明 `/docs` 和 `/api/v1/openapi.json` 为什么地址不同，并追踪 `/users/me` 到具体函数 |
| `backend/app/models.py` | SQLModel、`table=True`、User/Item 关系、UUID、输入/输出模型、密码字段 | 能区分 UserCreate / User / UserPublic，解释为什么响应没有 hashed_password |
| `backend/app/core/config.py` | Pydantic Settings、环境变量优先级、相对 `.env` 路径、数据库 DSN、密钥检查 | 能解释为什么从 backend 目录运行，以及宿主机和容器分别使用哪个数据库地址 |
| `backend/app/core/db.py`、`backend/app/api/deps.py` | Engine、Session 生命周期、`yield`、依赖注入、CurrentUser、权限判断 | 能说明每次请求如何取得并关闭 Session，以及 401 / 403 / 404 的触发位置 |
| `backend/app/core/security.py` | pwdlib 的 Argon2 / bcrypt、JWT 签名、sub / exp、token 校验 | 能解释密码如何存储、旧 bcrypt 如何升级、JWT 如何关联用户；不重新实现认证 |
| `backend/app/crud.py` | SQLModel 查询、commit / refresh、用户创建/更新、认证时哈希升级 | 能追踪从注册 JSON 到数据库记录的完整过程 |
| `backend/app/api/routes/users.py`、`backend/app/api/routes/login.py` | 公开注册、表单登录、当前用户、普通用户/管理员权限、重复邮箱、密码更新 | 能在 Swagger 中完成注册 → 登录 → Authorize → 查询当前用户，解释失败响应 |
| `backend/app/alembic/env.py`、`backend/app/alembic/versions/`、`backend/alembic.ini` | 元数据导入、连接配置、版本链、upgrade 与 current | 能说明为什么 init_db 不创建表，并核实当前为 `fe56fa70289e (head)` |
| `backend/tests/conftest.py` | fixture 作用域、TestClient、共享 Session、测试后的删除行为 | 能指出官方测试会删除 User/Item 数据，并使用独立 `_test` 数据库运行 |
| `backend/tests/api/routes/test_login.py`、`test_users.py`、`backend/tests/crud/test_user.py` | AAA 测试结构、数据库断言、mock、认证 headers、错误路径 | 能解释一个注册测试、一个权限测试、一个 bcrypt 升级测试，并独立运行整个测试集 |
| `backend/scripts/test-phase1.sh` | 独立测试数据库创建、环境变量覆盖、沿用 Alembic 与官方测试入口 | 能解释测试为什么不会清空开发库，以及为什么不能对开发库直接运行裸 pytest |

## B：理解主要用途即可

| 源码 / 配置 | 本阶段理解到什么程度 |
| --- | --- |
| `backend/app/api/routes/items.py`、`backend/tests/api/routes/test_items.py` | 理解标准 CRUD、owner_id 和访问权限；保留官方示例及测试 |
| `backend/app/initial_data.py`、`backend/app/backend_pre_start.py`、`backend/app/tests_pre_start.py` | 理解连接重试、管理员初始化和测试前置检查 |
| `backend/scripts/prestart.sh`、`tests-start.sh`、`test.sh` | 知道启动顺序：连接检查 → 迁移 → 初始数据；知道官方测试和覆盖率入口 |
| `backend/tests/utils/`、`backend/tests/scripts/`、`backend/tests/api/routes/test_private.py` | 理解随机测试数据、mock 和本地 private 辅助路由；private 由 ENVIRONMENT 控制 |
| `backend/app/api/routes/utils.py`、`backend/app/utils.py` | 知道健康检查返回 true，不主动查询数据库；了解邮件与找回密码工具的调用关系 |
| `backend/Dockerfile`、`compose.yml`、`compose.override.yml`、`compose.phase1.yml` | 理解 Python 镜像、uv 安装层、服务继承、端口、healthcheck、Volume 和独立 Compose 项目名 |
| `pyproject.toml`、`backend/pyproject.toml`、`uv.lock`、`.python-version` | 知道根目录是 uv workspace，虚拟环境在根 `.venv`；区分声明依赖与锁定版本 |
| `.env.example`、`scripts/init-local-env.py`、`.gitignore` | 理解随机密钥、0600 权限、不覆盖已有 .env，以及取消 Git 跟踪与忽略的区别 |
| `.github/workflows/test-backend.yml`、Ruff / mypy / ty 配置 | 理解 Python 3.12、生成环境文件、数据库健康检查、隔离测试和覆盖率阈值 |

## C：本阶段可以暂时跳过

- `frontend/`：React、路由、UI、生成的 SDK、前端及 Playwright 测试；本轮未安装或构建前端依赖。
- `bun.lock`、前端 package 配置及前端构建镜像。
- `compose.traefik.yml`、Compose 中的 Traefik / Adminer / 前端部分、域名、HTTPS 和部署标签。
- `deployment.md`、生产/预发布部署工作流、Smokeshow 发布、issue/PR 自动管理等模板维护自动化。
- `backend/app/email-templates/src/` 的 MJML 设计、邮件样式构建、真实 SMTP 服务接入。
- Sentry 的生产监控配置及扩展运维；当前 ENVIRONMENT 为 local。

## 本阶段学习验收

1. 在不查阅答案的情况下讲清注册、登录、JWT 校验、Session 关闭的调用链。
2. 说明 User 的数据库模型与公开响应模型为什么分开。
3. 能重新启动数据库、执行迁移、打开 Swagger，并运行 60 个官方测试。
4. 能说明测试数据库隔离、`.env` 保密和 Git 跟踪规则。
5. 保留本阶段范围；后续工作等待下一阶段需求，不自行增加文档业务、LLM 或异步任务。
