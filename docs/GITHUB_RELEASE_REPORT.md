# ADPP GitHub 发布报告

发布审计日期为 2026-11-29（北京时间）。

| 项目 | 结果 |
| --- | --- |
| 目标仓库 | [minos-xu/ADPP](https://github.com/minos-xu/ADPP)，已核实为公开仓库 |
| 分支 | `main`，与目标仓库的默认分支一致 |
| MVP 提交 SHA | `d2b2210bf1f1c23682daefe6180ebaaa7775e1a3` |
| MVP 文件变更 | 新增 36、修改 16、从索引删除 1 个上游环境模板。此报告另增 1 个文件。 |
| GitHub 推送 | 首次 HTTPS 推送因主机缺少 GitHub 凭据失败。完成 GitHub 设备授权后，MVP 提交已通过普通推送发布。 |
| 远程核验 | 已确认 GitHub 的 `HEAD` 和 `refs/heads/main` 均指向上述 MVP SHA，验证结果由后续文档提交记录。 |

## Git 边界与安全

- 在 ADPP 独立仓库内操作。从 FastAPI 固定基础 `a727535488542228dc19b13f217a104ad317c122` 创建 `main`，将官方模板配置为 `upstream`。公共提交使用目标账号的 GitHub noreply 地址。候选路径逐项暂存。
- 扫描了发布候选和本地 Git 引用可达的 4,004 个历史 blob。复核 API Key、JWT 与其他认证值、私钥、数据库与缓存连接串和历史占位符，未在发布候选或历史中发现实际密钥。根目录本地 `.env` 保留在忽略范围内，`.env.example` 的密钥字段为空。继承的 `frontend/.env` 仅含本机开发 API 地址，历史根目录 `.env` 是公开模板占位配置。 Gitleaks 对 MVP 快照报告 0 项。历史报告的三处命中均为 FastAPI 上游提交 `7f8bfc8` 中同一条 Jupyter 教程输出示例。
- 候选清单不含数据库或备份、上传文档、日志、缓存和本地验收 JSON。最新 DeepSeek 文档已核对本地密钥匹配、邮箱和绝对路径，公开报告使用合成数据和脱敏结果。

## 公开交付检查

| 项目 | 结果 |
| --- | --- |
| 许可证 | FastAPI 模板和 Folio 固定版本均为 MIT。保留 FastAPI 原始版权声明，并按授权将 ADPP 新增代码以 MIT 发布。对照 Folio 参考模块的源码并复核第三方依赖许可。见 [MVP 审计](MVP_AUDIT.md)。 |
| README | 检查项目范围、技术栈、架构、安装、Compose、环境变量、迁移、API、测试命令和边界。移除了开发机个人绝对路径，核对相对链接与公开目标链接。架构、序列和 ER 三幅 Mermaid 图在无头 Chromium 中成功生成 SVG。 |
| 自动化测试 | Python 3.10.20 与 3.12.14 各 98 项通过、0 失败、0 跳过，覆盖率均为 92%。使用项目现有测试入口与独立标记库。发布整理未修改测试用例或放宽断言。两次运行均有同一条上游 TestClient 弃用提示。 |
| 静态检查 | `git diff --check`、Ruff 检查与格式、mypy、ty 和 `uv lock --check --offline` 通过。 |
| Docker 与数据库 | 基础、Mock 和 DeepSeek 验收 Compose 配置均通过校验。 Dockerfile 在禁用镜像层缓存和构建网络的情况下，使用本地 uv 及公开依赖缓存重新构建通过。现有 Mock 栈的 API、PostgreSQL、Redis 与模拟模型健康，独立 Worker 运行，迁移容器正常退出。Alembic 全链升到 `ab1204e5f670`，两套测试库均无模型漂移。 |
| Mock 端到端 | PDF、DOCX、Markdown 和手动重试四个样例通过，验证了实际 Worker、持久化和所有者隔离。 |
| 真实模型 | 保留并复核已有 [DeepSeek 验收记录](REAL_LLM_VALIDATION.md)。三份合成文档经过 HTTP 上传、独立 Worker 与官方 DeepSeek，三条结构化结果已核对落库。该验收记录为 3 次请求、3 次成功、0 次重试。发布操作未发起额外模型调用。 |

## 尚未解决的问题

- 生产吞吐与可用性仍超出本次 MVP 验收范围。项目已知限制见 [README](../README.md#运行边界)。
