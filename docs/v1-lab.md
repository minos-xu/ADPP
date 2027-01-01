# 复现 ADPP V1 实验

本页使用上海专用实验目录和已创建的实验容器。仓库只含代码、评测题和匿名指标。服务器上保留 14 份公共文档的脱敏快照，未对外分发原文、向量和回答。没有该快照时可以从仓库重新生成报告，不能声称复现了同一语料的跑分。

## 一　现有实验环境

独立路径 `/home/ubuntu/adpp-v1-20270101` 下的 `repo` 存放评测源码，`deps` 含测试依赖，`logs` 含受限原始记录，`public.json` 是授权快照。`adpp-v1-lab` 仅连接专用实验容器，没有向宿主机发布端口。测试数据库使用 256 MiB tmpfs，停库后重新从公共快照导入。禁止把 POSTGRES_SERVER 指向线上库。

| 副本 | 来源 | 配置 |
| --- | --- | --- |
| adpp-v1-pg | postgres 18.7，镜像 eb63372c1e05 | 240 MiB，24 MB shared_buffers，30 个连接 |
| adpp-v1-redis | redis:7-alpine | 60 MiB |
| adpp-v1-e5、adpp-v1-e5-warm | adpp-cn:embedding，3b205ab912ce | 各 1 CPU，1160 MiB，二者不同时启动。V1 只读挂载新的 embedding_http.py |
| adpp-v1-run | adpp-cn:badcase-p0 | 580 MiB，工作目录 /repo/backend，代码与测试依赖只读。PYTHONPATH 为 /repo/backend:/repo:/deps |

先看当前工作分支与快照摘要。若实验环境已被回收或名称被其他服务占用，停止并重新建立独立副本。以下复现入口仅用于这批实验容器。首次启动先拉起 PG，再启动其余容器，显式以网络服务名寻址，避免重启后 IP 变化。

```bash
set -euo pipefail
umask 077
cd /home/ubuntu/adpp-v1-20270101
echo 'bd82f1aa3481a79c8f15d20fa386b4efd143577883d651746e78243410276b80  public.json' | sha256sum --strict -c -
for name in adpp-v1-pg adpp-v1-run adpp-v1-redis adpp-v1-e5-warm; do
  test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$name")" = adpp-v1-lab
done
docker start adpp-v1-pg
until docker exec adpp-v1-pg pg_isready -U postgres -d postgres >/dev/null; do sleep 1; done
docker start adpp-v1-redis adpp-v1-run adpp-v1-e5-warm
db() { docker exec -i adpp-v1-pg psql -U postgres -d postgres -v ON_ERROR_STOP=1 "$@"; }
test "$(db -Atc "select count(*) from pg_database where datname='adpp_v1_eval'")" = 0
db <<'SQL'
COMMENT ON DATABASE adpp_v1_mvp_test IS 'adpp:isolated-test-database';
CREATE DATABASE adpp_v1_eval;
COMMENT ON DATABASE adpp_v1_eval IS 'adpp:isolated-v1-eval';
SQL
lab=(docker exec -e POSTGRES_SERVER=adpp-v1-pg)
ev() { "${lab[@]}" -e POSTGRES_DB=adpp_v1_eval adpp-v1-run "$@"; }
"${lab[@]}" adpp-v1-run alembic upgrade head
ev alembic upgrade c5a2d90e5f17
ev python -B /repo/scripts/seed_v1_eval.py /data/public.json
ev alembic upgrade head
ev python -B -m app.services.rag.lexical
ev python -B -m app.services.rag.lexical
ev python -B -c "import httpx; assert httpx.get('http://adpp-v1-e5:8080/health').json()['dimension']==384"
```

`seed_v1_eval.py` 只在带指定标记的空评测库写入。按固定顺序载入 document、document_text 和 document_chunk，替换所有者与存储键。回填的首次和重复结果应为 105、0。旧应用的测试套件使用另一套独立库，不能对评测库执行清表测试。

## 二　运行顺序

以下是同环境的复核命令。原始批次使用了容器内已指定的独立 PG 地址，复核命令改用专用网络名。付费选项默认关闭。

```bash
"${lab[@]}" -e RAG_EMBEDDING_BACKEND=disabled -e RAG_EMBEDDING_DIMENSION=512 \
  -e RAG_EMBEDDING_MODEL=fixture -e REDIS_URL=redis://adpp-v1-redis:6379/0 \
  -e OPENAI_API_KEY=offline-test -e OPENAI_BASE_URL=https://test.invalid/v1 \
  -e SMTP_HOST=localhost -e EMAILS_FROM_EMAIL=tests@example.com -e AGENT_MAX_MODEL_REQUESTS=4 \
  adpp-v1-run python -m pytest -q -p no:cacheprovider --disable-warnings --tb=short
ev python -m pytest -q --disable-warnings --tb=short -p no:cacheprovider /repo/scripts/test_v1.py
ev python -B /repo/scripts/diagnose_v1.py
ticket=$(date -u +%Y%m%dT%H%M%SZ)
for w in 1.0 0.5; do
  "${lab[@]}" -e POSTGRES_DB=adpp_v1_eval -e ADPP_LEXICAL_WEIGHT="$w" \
    -e ADPP_EVAL_DIR="/logs/check-$ticket-$w" adpp-v1-run python -B /repo/scripts/run_v1_eval.py --layer 1
done
```

`scripts/diagnose_v1.py` 分开统计纯向量、纯词法、等权、半权重与窗口扩展。可用 `python3 -B repo/scripts/export_v1_metrics.py logs metrics` 在宿主机重新聚合已完成的实验。本地通过 `python -B scripts/render_v1_report.py` 从匿名指标重新生成评审文档。首查探针在实验主机执行 `python3 -B repo/scripts/probe_v1_warmup.py`，会启停两份专用模型容器，需等其他实验结束后单独执行。结束后若继续检索，请启动 `adpp-v1-e5-warm`。

### 已执行的付费批次记录

下列参数用于审计，**这批实验已结束，不要再次执行**。先跑旧口径 Layer 1，校验题集、指纹与准入，再由私有管道仅向当次进程注入已授权凭据。日志目录不含模型密钥。每次调用前追加账本，续跑只允许原批全部完成、同一快照、未熔断和目标文件不存在。

```text
python /repo/scripts/run_v1_eval.py --layer 1
python -B /repo/scripts/run_v1_eval.py --paid --layer 2
python -B /repo/scripts/replay_v1.py /logs
python -B /repo/scripts/run_v1_eval.py --paid --layer 2 --confirm
python -B /repo/scripts/run_v1_eval.py --paid --layer 2 --remaining
python3 -B scripts/export_v1_metrics.py ../logs ../metrics
```

后续获得新一轮授权，才可为独立实验使用 `python -B /repo/scripts/run_v1_eval.py --layer both --paid`。先完成上述两套 pytest，使用同一试验的固定专用输出目录。脚本先运行纯检索，存在指标下降或没有新增命中则关闭付费路径。等权在当前题集会被阻断。`--confirm` 与 `--remaining` 专用于本次修正的两阶段复验，通常只需首轮配对。200 次上限覆盖同一实验目录的全部批次，不能通过另开目录绕过。新跑分不能覆盖冻结报告，另存匿名指标并复核差异后再更新结论。

## 三　结束实验

```bash
docker stop adpp-v1-run adpp-v1-e5-warm adpp-v1-redis adpp-v1-pg
```

保留实验专用容器与网络以便复现，不执行全局清理。实验库为临时副本，先确认受限快照、校验摘要和匿名指标已保留。
