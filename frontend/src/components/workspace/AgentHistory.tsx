import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { History, Trash2 } from "lucide-react"
import { useState } from "react"
import type { DocumentLocation } from "@/client"
import { AgentResults, runStatus } from "./AgentResults"
import { agent, errorText } from "./api"

const events: Record<string, string> = {
  authorize: "核对授权范围",
  planner: "制定检索计划",
  tool_executor: "执行文档工具",
  evidence_review: "检查证据目录",
  finalize: "整理结果",
  claim_review: "复核综合陈述",
  output_validation: "校验输出",
  literal_scan: "扫描正文快照",
}

export function AgentHistory({
  owner,
  onOpen,
}: {
  owner: string
  onOpen: (location: DocumentLocation) => void
}) {
  const client = useQueryClient()
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<string>()
  const [confirm, setConfirm] = useState(false)
  const runs = useQuery({
    queryKey: ["agent-history", owner, offset],
    queryFn: ({ signal }) => agent.list(offset, signal),
  })
  const detail = useQuery({
    queryKey: ["agent-run", owner, selected],
    queryFn: ({ signal }) => agent.detail(selected ?? "", signal),
    enabled: !!selected,
    staleTime: 0,
  })
  const remove = useMutation({
    mutationFn: agent.remove,
    onSuccess: (_, id) => {
      if (selected === id) setSelected(undefined)
      setConfirm(false)
      client.removeQueries({ queryKey: ["agent-run", owner, id] })
      void client.invalidateQueries({ queryKey: ["agent-history", owner] })
    },
  })
  return (
    <div className="ws-history">
      <section className="ws-history-list" aria-label="历史执行">
        <h1>
          <History size={22} /> Agent 记录
        </h1>
        {runs.isPending && <p role="status">正在加载历史记录…</p>}
        {runs.error && <p role="alert">{errorText(runs.error)}</p>}
        {runs.data?.data.length === 0 && <p>暂无检索记录。</p>}
        {runs.data?.data.map((run) => (
          <button
            className="ws-history-row"
            type="button"
            key={run.id}
            aria-pressed={run.id === selected}
            onClick={() => {
              setSelected(run.id)
              setConfirm(false)
            }}
          >
            <small>
              {run.mode === "search" ? "智能搜索" : "文件定位"} ·{" "}
              {runStatus[run.status] ?? run.status}
            </small>
            <strong>{run.query}</strong>
            <time dateTime={run.created_at}>
              {new Date(run.created_at).toLocaleString("zh-CN")}
            </time>
          </button>
        ))}
        <div className="ws-history-actions">
          {offset > 0 && (
            <button
              className="ws-subtle"
              type="button"
              onClick={() => setOffset(Math.max(0, offset - 20))}
            >
              上一页
            </button>
          )}
          {runs.data?.next_offset != null && (
            <button
              className="ws-subtle"
              type="button"
              onClick={() => setOffset(runs.data?.next_offset ?? offset)}
            >
              下一页
            </button>
          )}
        </div>
      </section>
      <section className="ws-history-detail" aria-label="执行详情">
        {!selected && <p>选择一条记录可查看检索结果与执行事件。</p>}
        {selected && detail.isFetching && (
          <p role="status">正在复核来源与权限…</p>
        )}
        {detail.error && <p role="alert">{errorText(detail.error)}</p>}
        {!detail.isFetching && !detail.error && detail.data && (
          <>
            <header>
              <h2>{detail.data.query}</h2>
              {confirm ? (
                <div className="ws-history-actions">
                  <button
                    className="ws-danger"
                    type="button"
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(detail.data.id)}
                  >
                    确认删除
                  </button>
                  <button
                    className="ws-subtle"
                    type="button"
                    onClick={() => setConfirm(false)}
                  >
                    取消
                  </button>
                </div>
              ) : (
                <button
                  className="ws-subtle"
                  type="button"
                  onClick={() => setConfirm(true)}
                >
                  <Trash2 size={15} /> 删除记录
                </button>
              )}
            </header>
            {remove.error && <p role="alert">{errorText(remove.error)}</p>}
            <AgentResults run={detail.data} onOpen={onOpen} />
            {!!detail.data.trace.length && (
              <section className="ws-evidence">
                <h3>执行事件</h3>
                <ol className="ws-trace">
                  {detail.data.trace.map((event, index) => (
                    <li key={index}>
                      <strong>
                        {events[event.node_name] ?? event.node_name}
                      </strong>
                      {event.tool_name && <code>{event.tool_name}</code>}
                      <span>
                        {event.duration_ms} ms ·{" "}
                        {event.status === "ok" ? "完成" : "受限"}
                      </span>
                    </li>
                  ))}
                </ol>
              </section>
            )}
          </>
        )}
      </section>
    </div>
  )
}
