# ADPP · 多文档阅读与 Agent 搜索

**V1 混合检索候选分支**，基于已运行的 V2 工作台。当前公网演示仍为上海 badcase-p0。域名 adppflow.cn 跳转至 adpplab.cn，Caddy 转发至本机 8018 的 Nginx。仓库中的独立部署示例使用 8016。此次改动仅在隔离环境评测。

[实测报告](docs/v1-eval-report.md) · [面试与架构速查](docs/v1-interview-cheatsheet.md) · [上线与回滚](docs/v1-deploy-checklist.md)

新检索候选仍在验证中。[复现实验](docs/v1-lab.md)或在仓库根目录运行 `python -B scripts/render_v1_report.py`，即可从本批次的匿名指标重建评测报告和面试速查。

## 查询如何工作

- 用户在 React 工作台选择搜索或定位。FastAPI 认证后限定文档范围，PostgreSQL 18 先按 ACL、索引状态、正文版本和模型过滤。Worker 在写入时同步生成 384 维向量和词法列。向量服务使用本机 CPU 和只读挂载的 multilingual-e5-small。
- 问答首轮用原问直查。PG 归一化点积和 simple 全文检索按 RRF（k=60）融合，选中块在原 Segment 内扩展相邻内容。精确定位保留连续字符串匹配。
- LangGraph 让模型先评估证据。可以直接作答、拒答，或在有明确缺口时再查一轮。答案仍经过原文归属、数字校验、受限修复、语义复核与输出前重验。每次最多 20 条摘录、8,000 字符。FastAPI 通过 X-ADPP-Run-Id 返回标识，agent_run.trace_v1_json 保存阶段、用量、脱敏参数与证据位置。
- 发布模板默认保留 Plan-First。隔离验证时使用 `ADPP_ADAPTIVE=true`，等权 RRF 使用 `ADPP_LEXICAL_WEIGHT=1.0`。等权有首位命中退化，0.5 仅完成检索复测。请在独立集复验后再考虑切换。旧 BGE 索引不能直接用于 E5，需从原文重建。纯词法列升级只需迁移和回填。


在同一个工作台里阅读 PDF、DOCX 和 Markdown，给原文做笔记，再让 Agent 跨文档查找证据。点击回答中的引用可以回到原文，核对页码或段落。

[在线演示](https://adpplab.cn/) · [合成示例文档](docs/adpp_v2/phase6/demo_corpus/) · [发布配置](compose.release.yml)

## 用三份文档体验工作台

1. 使用管理员分配的账号登录。公开注册默认关闭。管理员维护公共库，普通用户可读取公共文档并管理自己的私人文档。
2. 在示例集中打开 **Thermal Sentinel.pdf**，连续滚动阅读，选中文字创建笔记。点击页内标记，核对笔记与原文高亮。
3. 结合 **Evidence Protocol.docx** 和 **Evaluation Notes.md** 提问，要求 Agent 分别列出各文档的依据。逐条打开引用，检查答案是否有原文支持。个人笔记独立保存，检索使用有权访问的文档原文。

## 系统架构

![从上传、异步解析到检索与引用定位](img/adpp-system-architecture.png)

- **阅读与笔记**　React 工作台通过 FastAPI 获取文档、阅读位置与笔记。API 依据登录身份和文档权限检查访问范围。
- **异步处理**　Redis 传递任务，Celery Worker 从共享文档卷读取原件，解析、分块并建立索引。PostgreSQL 保存文档元数据、任务、笔记和检索记录。
- **检索与回答**　LangGraph 编排检索和回答，E5 提供向量，兼容 OpenAI 接口的模型生成摘要和回答。API 和 Worker 共用模型预算，Redis 控制请求频率与并发。

## 代码导航

![工作台按职责划分的项目结构示意](img/adpp-project-structure.png)

图中展示历史模块职责。当前发布候选使用独立 E5 服务，以本页文字及分支代码为准。

| 要看什么 | 从这里开始 |
| --- | --- |
| 连续阅读、选区和笔记定位 | [阅读器](frontend/src/components/workspace/readers/) · [锚点](frontend/src/components/workspace/anchors.ts) |
| 登录、文档权限和笔记 API | [路由](backend/app/api/routes/) |
| 查询规划、证据和引用 | [Agent](backend/app/services/agent/) |
| 异步处理和向量服务 | [Worker](backend/app/worker.py) · [Embedding](backend/app/embedding_http.py) |
| 数据库版本与自动化测试 | [迁移](backend/app/alembic/versions/) · [后端测试](backend/tests/) · [浏览器测试](frontend/tests/) |

## 从源码构建

以下命令在仓库根目录执行，需要 Docker BuildKit、Docker Compose、Bun 和 Node.js。前端构建脚本会复制 PDF.js 所需的字体和字符映射。

```bash
docker build -f backend/Dockerfile -t adpp-backend:release .
docker build -f backend/Dockerfile --build-arg ADPP_INSTALL_RAG_LOCAL=1 -t adpp-embedding:release .
bun install --frozen-lockfile
(cd frontend && bun run build)
chmod -R a+rX frontend/dist
web_context=$(mktemp -d)
cp -R frontend/dist deploy/release/nginx.conf deploy/release/Dockerfile.web "$web_context/"
docker build -f "$web_context/Dockerfile.web" -t adpp-web:release "$web_context"
```

## 独立运行

将 [Compose 模板](deploy/release/compose.env.example)、[应用模板](deploy/release/runtime.env.example) 和 [向量服务模板](deploy/release/embedding.env.example) 复制到仓库外的私有目录，去掉文件名末尾的 `.example`。设置两个环境文件的绝对路径，保持数据库配置一致，生成独立的签名密钥和管理员密码。模型服务凭据仅写入私有运行配置。真实摘要和问答会使用模型额度。

准备完整的 `intfloat/multilingual-e5-small` 本地模型目录，将 `ADPP_BGE_MODEL_DIR` 指向该目录。容器通过只读挂载离线加载 384 维模型。ADPP_BGE_MODEL_DIR 沿用原有环境变量名。

```bash
export ADPP_CONFIG=/data/adpp-release/compose.env
docker compose --env-file "$ADPP_CONFIG" -f compose.release.yml config --quiet
docker compose --env-file "$ADPP_CONFIG" -f compose.release.yml up -d --pull never
docker compose --env-file "$ADPP_CONFIG" -f compose.release.yml ps -a
curl -fsS http://127.0.0.1:8016/api/v1/utils/health-check/
```

首次启动时，`migrate` 执行 Alembic 迁移并初始化管理员，成功后退出。其余六个服务常驻。浏览器访问 [本地工作台](http://127.0.0.1:8016/)。升级已有实例前先备份数据库、文档卷和 Redis，并按[发布清单](docs/v1-deploy-checklist.md)回填既有 Chunk 的词法索引。

## 许可证与来源

ADPP 新增代码采用 MIT，FastAPI 官方模板的原始版权声明保留在 [LICENSE](LICENSE)。项目基于 [FastAPI 官方模板的固定版本](https://github.com/fastapi/full-stack-fastapi-template/commit/a727535488542228dc19b13f217a104ad317c122)，复用其用户管理、JWT、数据库会话和初始迁移。

[Folio 固定版本](https://github.com/idkhgxyy/fastapi_starter/tree/657e21f0f2d691784d88f99ad295a530634b0110) 提供了文件类型分派、按所有者查询和上传后异步处理的设计参考。审计范围和第三方来源详见 [源码与许可证审计](docs/MVP_AUDIT.md)。
