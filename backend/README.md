# ADPP 后端

[项目 README](../README.md) 提供 Docker Compose、环境配置、迁移、API 和异步演示说明。[架构与学习文档](../docs/learning/README.md) 对照源码介绍文档上传、任务状态和模型调用。

## 本机测试

在仓库根目录初始化环境并启动 PostgreSQL。使用 [uv](https://docs.astral.sh/uv/) 安装锁定依赖。

```bash
test -f .env || python3 scripts/init-local-env.py
uv sync --locked --package app
docker compose -f compose.mvp.yml up -d --wait db
cd backend
POSTGRES_PORT=55437 bash scripts/test-phase1.sh "ADPP MVP"
uv run --locked --package app coverage report --fail-under=90
```

如果配置了其他宿主机数据库端口，将 55437 改为 `ADPP_POSTGRES_PORT` 的实际值。测试脚本迁移独立的 `*_mvp_test` 数据库，Pytest 在初始化与清理前校验数据库标记。迁移文件位于 [app/alembic/versions](app/alembic/versions)。
