# PHASE1_01_REPORT

验收日期：2026-11-21（Asia/Shanghai）。第一阶段九项验收全部通过；官方测试 60 / 60 通过，覆盖率 90%。

## 1. 项目真实工作目录

初始工作区为空。第一阶段在独立的 ADPP 仓库中完成。

所有项目文件变更均位于该目录；下载 uv wheel 使用了 `/tmp/aidpp-uv-bootstrap/` 临时目录。没有修改其他项目、系统 Python 或服务器权限。

## 2. 实际 Git 基础 Commit

官方仓库：[fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template)。

实际检出并验证的基础 Commit：[a727535488542228dc19b13f217a104ad317c122](https://github.com/fastapi/full-stack-fastapi-template/commit/a727535488542228dc19b13f217a104ad317c122)。Commit 日期 2026-06-25，标题 `📝 Update release notes`。

使用 `git clone --no-checkout` 后按完整 SHA 执行 detached checkout，未用 master 代替。最终 HEAD 保持该 SHA，本轮修改留在本地工作区；未创建提交、未推送 GitHub。

原版 `.env` 确实被跟踪。本轮执行 `git rm --cached -- .env`，删除索引中的环境文件，再为这个新克隆生成本地随机值。Git 状态中 `.env` 的 staged deletion 是预期结果，磁盘上的真实 `.env` 仍存在，权限为 0600，并被 `.gitignore` 忽略。没有重写官方历史，历史中的模板默认配置仍存在；本次生成的真实密钥没有进入索引或提交。

`backend/app/` 和 `backend/tests/` 对基础 Commit 的差异为空，入口、Router、JWT、pwdlib、User / Item、SQLModel、Alembic、Session 及全部官方测试均完整保留。

## 3. Python 及主要依赖版本

| 工具 / 依赖 | 实际版本 |
| --- | --- |
| Python | CPython 3.12.3（宿主机 `/usr/bin/python3`） |
| uv | 0.11.18（本项目 `.tools/bin/uv`） |
| Docker / Compose | 29.9.3 / v5.7.0 |
| PostgreSQL | 18.7，沿用模板 `postgres:18` 镜像 |
| FastAPI / Uvicorn | 0.136.3 / 0.40.0 |
| SQLModel / SQLAlchemy | 0.0.38 / 2.0.45 |
| Alembic / psycopg | 1.18.4 / 3.3.4 |
| Pydantic / pydantic-settings | 2.13.4 / 2.14.1 |
| pwdlib / PyJWT | 0.3.0 / 2.13.0 |
| pytest / coverage | 9.0.3 / 7.14.1 |

原模板 backend 要求 `>=3.10,<4.0`，Dockerfile 是 Python 3.10，各 Python CI 使用 3.10 / 3.11 / 3.13。现以 `.python-version=3.12`、`requires-python=">=3.12,<3.13"`、Docker Python 3.12 和 Python CI 3.12 统一本阶段版本。

根 `pyproject.toml` 是 uv workspace 配置，没有 `[project]` 或 Python 版本声明，因此保留原实现。环境实际创建于项目根 `.venv/`，不是 `backend/.venv/`；原 README 中旧环境路径不适用于当前 workspace。

在 Python 3.12.3 上实际重新生成 `uv.lock`、安装后端和原有开发依赖，`uv lock --check` 和 `uv pip check` 均通过。锁文件范围变为 `==3.12.*`，保留已有可用包版本，只移除了 Python 3.12 不再需要的 exceptiongroup / tomli 等分支和不匹配的 wheel 记录；未执行全量依赖升级。Ruff 保留官方 py310 兼容检查目标，以避免对原始源码进行与启动无关的语法改写。

uv 起初不在 PATH，未找到可复用安装。利用现有 Miniconda 的 pip 仅下载 uv wheel，然后用宿主机 Python 标准库解压 uv / uvx 到本项目；没有把包安装到系统或 Miniconda 环境。uv 缓存也位于项目 `.tools/uv-cache/`。

## 4. 项目目录结构简述

```text
ai-document-processing-platform/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口
│   │   ├── api/                 # Router、认证依赖、用户和 Item 接口
│   │   ├── core/                # Settings、Engine、密码和 JWT
│   │   ├── models.py / crud.py  # 官方 SQLModel 和数据访问
│   │   └── alembic/             # 官方迁移链
│   ├── tests/                  # 未修改的 60 个官方测试
│   ├── scripts/                # 官方启动/测试脚本及隔离测试入口
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/                   # 原样保留，本轮未安装或构建
├── scripts/init-local-env.py
├── docs/                       # 本报告及 A/B/C 学习清单
├── compose.yml / compose.override.yml
├── compose.phase1.yml          # 继承官方 db，仅启动本阶段数据库
├── pyproject.toml / uv.lock     # 根 workspace 和统一锁文件
├── .python-version / .env.example
├── .env                        # 本地真实配置，忽略且不跟踪
└── .tools/ / .venv/             # 本地工具、证据和 Python 环境，均忽略
```

## 5. 环境配置与日常启动

本机后来切换到 Conda 环境 `agent-ADPP`（Python 3.12.14），项目根 `.venv` 指向该环境。下方启动命令使用当前环境，第 3、6 节保留首次验收时的记录。

以下命令从项目根运行。当前真实 `.env` 已经生成，**无需再次初始化**。对于新检出的项目，在没有 `.env` 时执行：

```bash
python3 scripts/init-local-env.py
```

该脚本读取 `.env.example`，为 SECRET_KEY、FIRST_SUPERUSER_PASSWORD、POSTGRES_PASSWORD 分别生成安全随机值，以 0600 权限创建 `.env`，不输出密钥；如果文件已存在则拒绝覆盖。管理员邮箱为 `admin@example.com`，密码只保存在本地 `.env`，报告中不记录。需要使用管理员时在本地编辑器查看；普通用户可直接在 Swagger 注册。

当前项目的启动步骤：

```bash
conda activate agent-ADPP
uv --version
uv sync --locked --inexact --package app
docker compose -f compose.phase1.yml up -d --wait db
cd backend
uv run --locked --package app python --version
uv run --locked --package app bash scripts/prestart.sh
uv run --locked --package app fastapi run --host 127.0.0.1 --port 8000 app/main.py
```

最后一个命令保持前台运行，使用 Ctrl+C 停止。交付时 FastAPI 与 PostgreSQL 均正在运行。数据库可使用项目根目录下的 `docker compose -f compose.phase1.yml stop db` 停止，保留数据卷。

本机 Python 使用 `POSTGRES_SERVER=127.0.0.1`、`POSTGRES_PORT=5432`。数据库仅绑定宿主机回环地址，避免开放远程数据库访问。容器内后端需要连接 `db:5432`，原 `compose.yml` 已覆盖 `POSTGRES_SERVER=db`；如果以后改动宿主机映射端口，容器后端的 POSTGRES_PORT 仍须保持 5432。

`compose.phase1.yml` 通过 extends 复用官方 `db` 服务，项目名是 `ai-document-processing-platform-phase1`，新数据卷为 `ai-document-processing-platform-phase1_app-db-data`。原先运行的其他项目 PostgreSQL / Redis 和所有既有 Volume 均未更改；本项目只启动 db，没有启动前端、代理或邮件服务。

Settings 从相对路径 `../.env` 加载配置，因此后端命令应从 backend 目录运行。连接密钥与数据库 Volume 需要一起保留；重新生成密码不会自动更改已有数据库的密码。

在远程 VS Code 环境访问 Swagger 时，将远端 8000 端口转发到本地，再访问回环地址。本轮没有修改防火墙或绑定到公网。

## 6. 实际执行的主要命令

执行过的检查：

```bash
pwd
ls -la
git status --short
python --version
python3 --version
uv --version
docker --version
docker compose version
docker info --format '{{.ServerVersion}}'
docker ps --format '{{.Names}}\t{{.Status}}\t{{.Ports}}'
docker volume ls --format '{{.Name}}'
```

首次 `python --version` 与 `uv --version` 返回 command not found。宿主机 `python3 --version` 返回 3.12.3，项目环境中的 `uv run --locked --package app python --version` 也返回 3.12.3。

检出与源码核实：

```bash
git clone --no-checkout https://github.com/fastapi/full-stack-fastapi-template.git ai-document-processing-platform
git -C ai-document-processing-platform checkout --detach a727535488542228dc19b13f217a104ad317c122
cd ai-document-processing-platform
git rev-parse HEAD
git log -1 --format='%H%n%cs%n%s'
git ls-files --stage -- .env
git cat-file -e HEAD:.env
```

通过 cat / sed / rg 阅读根和 backend 的 pyproject、uv.lock、Dockerfile、Compose、Python CI，以及用户指定的 conftest、test_login、test_users、crud/test_user，再核实入口、认证、模型与迁移。本次没有读取并打印真实 `.env` 内容，只检查变量名和权限。

项目内 uv 的实际获取方式：

```bash
mkdir -p /tmp/aidpp-uv-bootstrap
python3 -m pip download --index-url https://pypi.org/simple --no-deps --only-binary=:all: --dest /tmp/aidpp-uv-bootstrap uv==0.11.18
```

随后以 `python3` 的 `zipfile.ZipFile` 从该 wheel 提取 `/scripts/uv` 和 `/scripts/uvx` 到 `.tools/bin/`，设置 0755 权限，并执行 `.tools/bin/uv --version`。此前尝试使用环境默认 pip 镜像下载 uv 0.9.26，镜像返回无可用发行版；改用官方 PyPI 取得与模板 CI 一致的 0.11.18。

环境与依赖：

```bash
git rm --cached -- .env
# 仅替换这个全新克隆中的官方默认 .env，随后生成私密本地配置。
python3 scripts/init-local-env.py
export PATH="$PWD/.tools/bin:$PATH" UV_CACHE_DIR="$PWD/.tools/uv-cache" UV_PYTHON_DOWNLOADS=never
uv lock --python /usr/bin/python3
uv sync --locked --package app --python /usr/bin/python3
uv lock --check --python /usr/bin/python3
uv pip check
git check-ignore .env
stat -c '%a %n' .env
```

数据库与迁移：

```bash
docker compose -f compose.phase1.yml config --quiet
docker compose -f compose.phase1.yml up -d --wait --wait-timeout 90 db
docker compose -f compose.phase1.yml ps
docker compose -f compose.phase1.yml exec -T db sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
cd backend
uv run --locked --package app bash scripts/prestart.sh
uv run --locked --package app alembic current
```

API、测试与质量检查：

```bash
# backend 目录
uv run --locked --package app fastapi run --host 127.0.0.1 --port 8000 app/main.py
# 另一个终端，同样从 backend 目录运行
uv run --locked --package app python ../.tools/verify-api.py
bash scripts/test-phase1.sh 'Phase 1 official backend tests'
uv run --locked --package app coverage report --fail-under=90

# 项目根目录
uv run --locked --package app ruff check backend/app backend/tests scripts/init-local-env.py
uv run --locked --package app ruff format --check backend/app backend/tests scripts/init-local-env.py
uv run --locked --package app mypy backend/app
uv run --locked --package app ty check backend/app
bash -n backend/scripts/test-phase1.sh
```

还在临时目录模拟 Dockerfile 第一层的根 pyproject / uv.lock 输入，执行 `uv sync --frozen --no-install-workspace --package app --dry-run --python /usr/bin/python3`，解析通过。没有构建完整后端镜像，也没有运行 GitHub Actions 或任何前端命令。

## 7. API 与数据库验证结果

以下为真实 HTTP 请求到 `127.0.0.1:8000` 的验证，未以 TestClient 结果代替启动验收。

| 验证 | 实际结果 |
| --- | --- |
| GET `/docs` | 200，含 Swagger UI HTML |
| GET `/api/v1/openapi.json` | 200，15 个路径，含注册接口 |
| GET `/openapi.json` | 404；官方配置的 schema 路径带 `/api/v1`，符合预期 |
| GET `/api/v1/utils/health-check/` | 200，JSON `true` |
| POST `/api/v1/users/signup` | 200，创建随机测试用户，响应不含 hashed_password |
| POST `/api/v1/login/access-token` | 200，通过表单 username / password 登录，取得 bearer JWT |
| GET `/api/v1/users/me` 携带 JWT | 200，邮箱与注册身份一致 |
| GET `/api/v1/users/me` 不带 JWT | 401 |
| POST `/api/v1/items/` 与 GET `/api/v1/items/{id}` | 均 200，官方 Item 示例可用 |
| 冒烟数据清理 | 仅删除本轮创建的临时 Item 和临时用户，均 200 |
| PostgreSQL healthcheck / pg_isready | healthy / accepting connections |
| 数据库连接与表查询 | 连接成功；`user`、`item`、`alembic_version` 存在 |
| Alembic | 全部 5 个迁移成功，当前 `fe56fa70289e (head)` |

迁移链：`e2412789c190 → 9c0a54914c78 → d98dd8ec85a3 → 1a31ce608336 → fe56fa70289e`。

官方健康检查只返回 true，本身不探测数据库，因此同时通过官方 prestart、SQL 查询和实际注册/登录证明数据库连接可用。JWT、密码、数据库 DSN 均未记录到报告或验收输出。

## 8. 测试结果

先阅读了要求的四个测试文件，并确认官方 session fixture 会在 teardown 删除 Item 和 User。新增的轻量脚本 `backend/scripts/test-phase1.sh` 从开发数据库名称派生独立 `ai_document_processing_test` 数据库，仅在不存在时创建，然后用同一套 Alembic 迁移并调用原 `tests-start.sh → test.sh → coverage run -m pytest tests/`。没有改写测试断言、删除测试或添加 skip。

重新执行时从 backend 目录运行 `bash scripts/test-phase1.sh`；不应直接在开发库配置下运行裸 pytest。

| 测试模块 | 总数 | 通过 | 失败 | 跳过 |
| --- | ---: | ---: | ---: | ---: |
| API / Item | 11 | 11 | 0 | 0 |
| API / 登录 | 9 | 9 | 0 | 0 |
| API / private 辅助路由 | 1 | 1 | 0 | 0 |
| API / 用户 | 27 | 27 | 0 | 0 |
| CRUD / 用户 | 10 | 10 | 0 | 0 |
| 启动与测试前置脚本 | 2 | 2 | 0 | 0 |
| **合计** | **60** | **60** | **0** | **0** |

原始输出：`60 passed, 1 warning in 9.08s`。Coverage 642 条语句、64 条未覆盖，显示 90%，`coverage report --fail-under=90` 通过。

质量检查：Ruff 检查通过，39 个 Python 文件格式检查通过；mypy 检查 27 个源码文件无问题，ty 检查通过；新增 shell 入口语法检查通过。Git diff 证明官方 app 与 tests 源码保持原样。

环境问题与已有问题区分：

- **环境问题，已解决**：普通执行器出现 `bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted`，改用获准执行方式完成检查，未修改服务器配置；缺少 python 命令别名和 uv，使用现有 Python 3.12.3 与项目内 uv；默认 pip 镜像无 uv，改用官方源。
- **启动会话问题，已解决**：第一次后台 nohup 启动未保留下进程，HTTP 初次连接被拒绝；改用执行器保留的前台会话后真实 HTTP 全流程通过。这不是应用代码失败。
- **已有依赖提示，非失败**：FastAPI / Starlette 的 TestClient 提示 httpx 适配将弃用，建议后续使用 httpx2。此组合来自模板原有锁定依赖；本轮保留官方依赖，不为提示进行额外升级。
- **本轮调整中发现且已修正**：尝试将 Ruff target 提升为 py312 会对官方 Self / UTC 写法产生 4 条 pyupgrade 提示；恢复官方 Ruff target 后全部检查通过。没有遗留新增检查失败。
- **官方原始测试失败 / 本次修改导致测试失败**：均为 0。

本地原始证据位于 `.tools/pytest-phase1.log`、`.tools/api-verification.json`、`.tools/verify-api.py` 和 `backend/htmlcov/index.html`；这些是被 Git 忽略的本地运行产物。本报告记录了可交付的结果与复现命令。

## 9. 修改文件列表

| 文件 | 修改目的 |
| --- | --- |
| `.env` | 从 Git 索引删除；本地重新生成，0600，不提交真实内容 |
| `.env.example`（新增） | 无密钥的本地配置模板 |
| `.gitignore` | 忽略真实环境文件、项目工具、虚拟环境和缓存，允许 .env.example |
| `.python-version`（新增） | 固定 3.12 |
| `backend/pyproject.toml` | 将项目 Python 范围固定为 3.12 系列，保留所有官方依赖与检查配置 |
| `uv.lock` | 为 Python 3.12 重新生成统一锁文件 |
| `backend/Dockerfile` | 使用 Python 3.12，uv 对齐模板 CI 的 0.11.18 |
| `compose.phase1.yml`（新增） | 复用官方 db，独立项目资源，仅回环端口，不启动全栈 |
| `scripts/init-local-env.py`（新增） | 生成私密环境文件，不覆盖、不打印密钥 |
| `backend/scripts/test-phase1.sh`（新增） | 独立测试数据库，复用官方迁移和完整测试流程 |
| `.github/workflows/test-backend.yml` | Python 3.12、初始化环境、仅 db、隔离测试、清理容器时保留卷 |
| `.github/workflows/pre-commit.yml` | Python 3.12，补充已取消跟踪的环境文件初始化 |
| `.github/workflows/playwright.yml` | Python 3.12，补充环境初始化及对应的变更过滤路径 |
| `.github/workflows/smokeshow.yml` | Python 3.12，保持 workspace 的 Python 兼容范围 |
| `.github/workflows/test-docker-compose.yml` | 补充已取消跟踪的环境文件初始化 |
| `docs/PHASE1_01_REPORT.md`（新增） | 第一阶段交付与验收记录 |
| `docs/PHASE1_SOURCE_LEARNING.md`（新增） | A/B/C 源码学习清单与学习验收标准 |

CI 的前端相关原有流程仅做环境一致性维护，本轮没有执行安装/构建/浏览器测试。没有新增业务表、ORM、认证实现、Redis、Celery 或 LLM。

## 10. 未解决问题与验证边界

本阶段无阻塞项。九项条件均已实际证明：目标目录、Python 3.12、依赖安装、PostgreSQL、迁移、API 启动、Swagger、注册/登录、官方测试。

保留一条上游 TestClient 弃用提示。完整后端 Docker 镜像构建、容器内后端启动、GitHub Actions、前端 UI、SMTP、生产部署不在本轮已验证范围；不能将本地通过解释为这些链路已经通过。原始全栈文档仍保留，当前阶段以本报告中的启动命令为准。

## 11. 下一步建议

先按 [源码学习清单](PHASE1_SOURCE_LEARNING.md) 完成 A 级阅读和手动复现，重点练习用户认证、Session 生命周期、迁移与测试隔离。独立复现一次“启动数据库 → 官方 prestart → Swagger 注册/登录 → 全部测试”后，再根据下一阶段明确需求规划功能。

本轮工作到第一阶段验收为止，不自动进入文档管理、LLM 或异步任务开发。
