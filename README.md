# ADPP V2 · AI Document Processing Platform

在同一个工作台里阅读 PDF、DOCX 和 Markdown，给原文做笔记，再让 Agent 跨文档查找证据。点击回答中的引用可以回到原文，核对页码或段落。

[在线演示](https://adppflow.cn/) · [合成示例文档](docs/adpp_v2/phase6/demo_corpus/) · [发布配置](compose.release.yml)

## 用三份文档体验工作台

1. 使用管理员分配的账号登录。公开注册默认关闭。管理员维护公共库，普通用户可读取公共文档并管理自己的私人文档。
2. 在示例集中打开 **Thermal Sentinel.pdf**，连续滚动阅读，选中文字创建笔记。点击页内标记，核对笔记与原文高亮。
3. 结合 **Evidence Protocol.docx** 和 **Evaluation Notes.md** 提问，要求 Agent 分别列出各文档的依据。逐条打开引用，检查答案是否有原文支持。个人笔记独立保存，检索使用有权访问的文档原文。

## 系统架构

![从上传、异步解析到检索与引用定位](img/adpp-system-architecture.png)

- **阅读与笔记**　React 工作台通过 FastAPI 获取文档、阅读位置与笔记。API 依据登录身份和文档权限检查访问范围。
- **异步处理**　Redis 传递任务，Celery Worker 从共享文档卷读取原件，解析、分块并建立索引。PostgreSQL 保存文档元数据、任务、笔记和检索记录。
- **检索与回答**　LangGraph 编排检索和回答，BGE 提供向量，兼容 OpenAI 接口的模型生成摘要和回答。API 和 Worker 共用模型预算，Redis 控制请求频率与并发。

## 代码导航

![工作台按职责划分的项目结构示意](img/adpp-project-structure.png)

图中展示模块职责。V2 的实际入口如下，发布环境使用独立的 BGE 服务。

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

准备完整的 `BAAI/bge-small-zh-v1.5` 本地模型目录，将 `ADPP_BGE_MODEL_DIR` 指向该目录。容器通过只读挂载离线加载 512 维模型。

```bash
export ADPP_CONFIG=/data/adpp-release/compose.env
docker compose --env-file "$ADPP_CONFIG" -f compose.release.yml config --quiet
docker compose --env-file "$ADPP_CONFIG" -f compose.release.yml up -d --pull never
docker compose --env-file "$ADPP_CONFIG" -f compose.release.yml ps -a
curl -fsS http://127.0.0.1:8016/api/v1/utils/health-check/
```

首次启动时，`migrate` 执行 Alembic 迁移并初始化管理员，成功后退出。其余六个服务常驻。浏览器访问 [本地工作台](http://127.0.0.1:8016/)。升级已有实例前先备份数据库、文档卷和 Redis。

## 许可证与来源

ADPP 新增代码采用 MIT，FastAPI 官方模板的原始版权声明保留在 [LICENSE](LICENSE)。项目基于 [FastAPI 官方模板的固定版本](https://github.com/fastapi/full-stack-fastapi-template/commit/a727535488542228dc19b13f217a104ad317c122)，复用其用户管理、JWT、数据库会话和初始迁移。

[Folio 固定版本](https://github.com/idkhgxyy/fastapi_starter/tree/657e21f0f2d691784d88f99ad295a530634b0110) 提供了文件类型分派、按所有者查询和上传后异步处理的设计参考。审计范围和第三方来源详见 [源码与许可证审计](docs/MVP_AUDIT.md)。
