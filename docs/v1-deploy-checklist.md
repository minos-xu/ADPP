# V1 发布和回滚清单

**上海 V1 已上线，2027-01-02。** 服务代码来自 `e3d3107`，前端使用同源 API。保留 `badcase-p0` 与 `web-notes-v4` 供回退。以下清单供后续维护使用，已完成迁移的实例无需重放完整流程。

| 公网验收项目 | 实际结果 |
| --- | --- |
| 运行配置 | 六个核心容器健康，E5 384 维，LangGraph 自适应问答，RRF 两路权重各 1.0 |
| 数据库 | Alembic `d60aef510002`，614/614 块均有非空词法向量，GIN 索引存在 |
| Chrome 登录与资源 | HTTPS 同源登录、健康接口均为 200，入口 JS 摘要与构建产物一致 |
| 仅公共库问答 | Thermal Sentinel 告警阈值为 70°C，点击引用跳转第 1 页并高亮原文 |
| 仅公共库拒答 | 文档未提供温度传感器具体型号，返回 `insufficient_evidence`，无答案和引用 |
| 检索轨迹 | 两次 `X-ADPP-Run-Id` 均与响应和持久化记录一致，均使用混合检索并走快路径 |

本次公网检查覆盖两题。慢路径评测、首位命中退化和 Q08 漏答见[隔离评测报告](v1-eval-report.md)。后续发布仍需用独立题集验证。

## 1　先过验收门槛

- [ ] 冻结新的独立题集，复查跨文档事实完整性、拒答和注入。单独决定词法权重，并用相同权重跑完整配对。不得把 0.5 的检索分数与 1.0 的端到端成绩拼接。
- [ ] 权限、版本、伪造引用和拒答任一退化均暂缓。检查 DOI、HDBSCAN、多页重复引文、索引截断、同题重复查询和错误重试。完成浏览器端点击回原文的验收。
- [ ] 在生产等价的独立栈恢复备份并演练回滚。检查 PG 18、E5 模型目录、CPU、内存和可用空间，验证 Docker Compose 支持 `--wait`。确认原有演示登录参数和代理规则不被覆盖。
- [ ] 本页分段执行。务必在已审核的发布提交和干净工作区运行。原发布目录和两个 Compose 文件不得覆盖。故障时直接使用文末命令。

## 2　锁定原版本并准备镜像

```bash
set -euo pipefail
umask 077
test "$(git rev-parse HEAD)" = "${REVIEWED_COMMIT:?Set the reviewed full commit ID}"
test -z "$(git status --porcelain)"
ROOT=/opt/adpp-cn
REL=$(git rev-parse --short=12 HEAD)
B=/data/adpp-v1-backup/$REL
mkdir -p -m 700 /data/adpp-v1-backup
mkdir -m 700 "$B"
dc=(docker compose --project-directory "$ROOT" -p adpp-release-cn --env-file "$ROOT/.env"
    -f "$ROOT/compose.yml" -f "$ROOT/compose.override.yml")
"${dc[@]}" config --quiet
"${dc[@]}" ps
"${dc[@]}" config --images
for pair in backend:badcase-p0 worker:worker embedding:embedding proxy:web-notes-v4; do
  svc=${pair%:*}
  img=adpp-cn:${pair#*:}
  old=$(docker inspect -f '{{.Image}}' "$("${dc[@]}" ps -q "$svc")")
  test "$old" = "$(docker image inspect -f '{{.Id}}' "$img")"
  echo "$svc $img $old" >>"$B/images.txt"
done
df -h "$B" /var/lib/docker
free -h
```

旧镜像保留原标签。新镜像使用提交号，不能重用旧标签。此次 Python 无新增依赖，以下从已核对的本地镜像复制应用层，Embedding 保留现成 CPU 依赖。若基础镜像、锁文件或模型已变更，停止并重新验证构建。在专用构建目录准备已授权的前端生产配置和依赖缓存，避免把私有环境文件复制到构建上下文。

```bash
ctx=$(mktemp -d)
git archive HEAD backend/app | tar -xf - -C "$ctx"
printf '%s\n' 'FROM adpp-cn:badcase-p0' 'COPY backend/app/ /app/backend/app/' >"$ctx/Dockerfile.api"
printf '%s\n' 'FROM adpp-cn:embedding' 'COPY backend/app/embedding_http.py /app/backend/app/embedding_http.py' >"$ctx/Dockerfile.e5"
docker build --network=none --pull=false -f "$ctx/Dockerfile.api" -t adpp-cn:v1-api-$REL "$ctx"
docker build --network=none --pull=false -f "$ctx/Dockerfile.e5" -t adpp-cn:v1-e5-$REL "$ctx"
bun install --frozen-lockfile
(cd frontend && VITE_API_URL='' bun run build)
python3 -B deploy/release/check_origin.py frontend/dist
web=$(mktemp -d)
cp -R frontend/dist "$web/"
printf '%s\n' 'FROM adpp-cn:web-notes-v4' 'COPY dist/ /usr/share/nginx/html/' >"$web/Dockerfile"
chmod -R a+rX "$web/dist"
docker build --network=none --pull=false -t adpp-cn:v1-web-$REL-origin "$web"
```

新 Worker 使用与后端相同的应用镜像，继续沿用原有 Celery 启动命令。显式提供已经验收的权重，不使用未评测结果。Nginx 会继续挂载原来的配置。生产的 migrate 服务原指向旧镜像，所以单独覆盖，迁移实际使用新 backend 执行。

```bash
REVIEWED_WEIGHT=1.0
cat >"$B/v1.yml" <<EOF
services:
  backend:
    image: adpp-cn:v1-api-$REL
    environment:
      ADPP_ADAPTIVE: "true"
      ADPP_LEXICAL_WEIGHT: "$REVIEWED_WEIGHT"
      AGENT_MAX_MODEL_REQUESTS: "5"
  worker:
    image: adpp-cn:v1-api-$REL
  migrate:
    image: adpp-cn:v1-api-$REL
  embedding:
    image: adpp-cn:v1-e5-$REL
  proxy:
    image: adpp-cn:v1-web-$REL-origin
EOF
v1=("${dc[@]}" -f "$B/v1.yml")
"${v1[@]}" config --quiet
"${v1[@]}" config --images
```

## 3　维护窗口内备份、迁移与回填

生产备份含敏感数据，只留在受限目录，另按原有备份策略加密保管。先排空任务，再暂停入口和写入进程。确认管理员掌握原配置和可用回滚命令。任何一步失败都不要继续切换。

```bash
cp -a "$ROOT/.env" "$ROOT/config" "$ROOT/compose.yml" "$ROOT/compose.override.yml" "$B/"
backend_id=$("${dc[@]}" ps -q backend)
redis_id=$("${dc[@]}" ps -q redis)
"${dc[@]}" stop --timeout 100 proxy backend worker
"${dc[@]}" exec -T db sh -ec 'pg_dump -Fc --no-owner --no-acl -U "$POSTGRES_USER" "$POSTGRES_DB"' >"$B/postgres.dump"
"${dc[@]}" exec -T db pg_restore -l <"$B/postgres.dump" >"$B/restore.list"
docker cp "$backend_id:/data/documents/." - >"$B/documents.tar"
"${dc[@]}" exec -T redis redis-cli SAVE | grep -qx OK
docker cp "$redis_id:/data/." - >"$B/redis.tar"
(cd "$B" && sha256sum postgres.dump documents.tar redis.tar images.txt >SHA256SUMS && sha256sum --strict -c SHA256SUMS)
"${v1[@]}" run --rm --no-deps backend alembic current
```

仅从 `c5a2d90e5f17` 这一已核对起点升级。GIN 创建会占用锁和磁盘。先在副本计时，勿在活跃写入期间盲建索引。

```bash
"${v1[@]}" run --rm --no-deps backend alembic upgrade d60aef510002
"${v1[@]}" run --rm --no-deps backend python -m app.services.rag.lexical
"${v1[@]}" run --rm --no-deps backend python -m app.services.rag.lexical
"${dc[@]}" exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT version_num FROM alembic_version;
SELECT count(*) AS chunks, count(*) FILTER (WHERE search_tsv IS NULL) AS missing FROM document_chunk;
SELECT indexdef FROM pg_indexes WHERE indexname='ix_chunk_search_tsv';
SELECT embedding_model, cardinality(embedding), count(*) FROM document_chunk GROUP BY 1,2;
SQL
```

必须确认 missing 为 0，二次回填为 0，GIN 存在，当前有效索引为 E5 384 维。原 B0 写入的空列可再次回填。无需重建 E5 或改动原文。旧服务的初始化脚本不一定理解新 revision，不要在回滚时运行旧 migrate。

## 4　启用与健康检查

```bash
"${v1[@]}" up -d --no-deps --pull never --no-build --wait --wait-timeout 180 embedding
"${v1[@]}" up -d --no-deps --pull never --no-build --wait --wait-timeout 180 backend worker
"${v1[@]}" up -d --no-deps --pull never --no-build --wait --wait-timeout 90 proxy
"${v1[@]}" ps
curl -fsS http://127.0.0.1:8018/api/v1/utils/health-check/
curl -fsS https://adpplab.cn/api/v1/utils/health-check/
curl -fsSL -o /dev/null -w '%{url_effective} %{http_code}\n' https://adppflow.cn/
docker stats --no-stream $("${v1[@]}" ps -q)
```

上海 Nginx 会在 `</body>` 前注入备案页脚。发布前从已审核的旧版留存该页脚的 SHA256，切换后仅允许这一次固定插入，逐字节核对入口 JS、CSS 和其他 HTML。未配置注入的站点省略页脚参数。浏览器还需确认登录 POST 到当前站点的 `/api/v1/login/access-token`。

```bash
python3 -B deploy/release/verify_web.py --dist frontend/dist --footer-sha256 "${APPROVED_FOOTER_SHA256:?Use the pre-release footer digest}"
```

核对登录页资源指纹、专用账号、快慢路径、引文回跳、拒答、历史可读、跨用户不可见、截断提示及响应头。按 run_id 检查 `agent_run.trace_v1_json` 成本事件，核对启动期间无重启和 OOM。发布通过后明确记录第三个 Compose 文件路径，后续运维持续使用三文件组合。未通过则立即执行回退。

## 5　一键回退到 B0

在本分支仓库根目录，用已核实的备份目录执行。脚本先验证备份和四个原镜像 ID，再恢复原始双文件组合，不操作数据库、Redis、卷、模型文件、DNS 或密钥。上海前两次切换分别触发了备案页脚校验问题和前端 API 地址问题，两次均使用原镜像回退。

```bash
bash deploy/release/v1-rollback.sh "$B"
```

恢复后检查公网、登录、历史与原文定位。两次迁移只增加可空列及索引，保留它们即可。B0 继续读旧格式 trace_json，V1 明细独立存储。禁止为了回退代码直接还原旧数据库覆盖新写入。若迁移或数据完整性故障，停止入口，另起隔离库验证 dump 与文档备份，再由负责人决定恢复方案。
