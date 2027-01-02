import { ArrowUpRight, CircleCheck, FileText, FolderSearch } from "lucide-react"
import type {
  Citation,
  Coverage,
  DocumentLocation,
  LocateResult,
  RunDetail,
  SearchResult,
} from "@/client"

export const runStatus: Record<string, string> = {
  ok: "已完成",
  insufficient_evidence: "证据不足",
  invalid_model_output: "模型返回格式有误",
  timed_out: "检索超时",
  failed: "检索失败",
}

export function positionLabel(location: DocumentLocation) {
  const locator = location.source_locator
  if (location.page_number != null) return `第 ${location.page_number} 页`
  if (locator?.paragraph != null) return `段落 ${locator.paragraph}`
  if (locator?.table != null)
    return `表格 ${locator.table} · 第 ${locator.row} 行`
  if (locator?.source_line != null) return `源文第 ${locator.source_line} 行`
  return "文档位置"
}

function coverageText(coverage: Coverage) {
  if (coverage.limits?.includes("index_truncated"))
    return "当前范围内有文档只建立了部分索引，未命中时请打开原文核对后续内容。"
  if (coverage.match_mode === "literal") {
    if (coverage.exhaustive)
      return `已核对 ${coverage.scanned_documents ?? 0} 份正文快照的区分大小写字面匹配。`
    return `已核对 ${coverage.scanned_documents ?? 0} / ${coverage.eligible_documents} 份正文快照。快照缺失、截断或达到预算时，结果可能不完整。`
  }
  return `最多检索本次纳入的 ${coverage.scoped_documents} / ${coverage.eligible_documents} 份文档。混合检索可能遗漏相关文件。`
}

type OpenLocation = (location: DocumentLocation) => void

function EvidenceCard({
  item,
  open,
  number,
}: {
  item: Citation
  open: OpenLocation
  number?: number
}) {
  const method = {
    keyword: "关键词命中",
    semantic: "检索命中",
    section: "原文正文块",
  }[item.retrieval_method]
  return (
    <article className="ws-citation">
      <button
        type="button"
        onClick={() => open(item.location)}
        aria-label={`打开原文 ${item.location.filename} ${positionLabel(item.location)}`}
      >
        <FileText size={16} />
        <strong>
          {number ? `[${number}] ` : ""}
          {item.location.filename}
        </strong>
        <ArrowUpRight size={15} />
      </button>
      <small>
        {method} · {positionLabel(item.location)}
      </small>
      <blockquote>{item.excerpt}</blockquote>
    </article>
  )
}

function isLocate(result: SearchResult | LocateResult): result is LocateResult {
  return "matched_count" in result
}

export function AgentResults({
  run,
  onOpen,
}: {
  run: RunDetail
  onOpen: OpenLocation
}) {
  if (run.invalidated_reason)
    return (
      <p className="ws-agent-notice" role="status">
        来源权限或原文版本已变化，历史结果已隐藏。
      </p>
    )
  const result = run.result
  if (!result) return <p role="status">结果暂不可用。</p>
  const locate = isLocate(result)
  const sources = locate ? [] : (result.citations ?? [])
  return (
    <div className="ws-agent-results" aria-label="检索结果">
      <div className="ws-assist-status" role="status">
        {result.status === "ok" && <CircleCheck size={16} />}
        {runStatus[result.status]} · {run.tool_call_count} 次工具调用 ·{" "}
        {(run.duration_ms / 1000).toFixed(1)} 秒
      </div>
      {result.status === "insufficient_evidence" && (
        <p className="ws-agent-notice">
          当前检索范围内证据不足，无法给出可信结果。
        </p>
      )}
      {result.status === "timed_out" && (
        <p className="ws-agent-notice" role="alert">
          已达到检索时限。可以缩小检索范围后重试。
        </p>
      )}
      {["invalid_model_output", "failed"].includes(result.status) && (
        <p className="ws-agent-notice" role="alert">
          这次请求未能生成可用结果，请稍后重试。
        </p>
      )}
      {result.coverage && (
        <p className="ws-agent-coverage">{coverageText(result.coverage)}</p>
      )}
      {result.status === "ok" &&
        (locate ? (
          <section className="ws-evidence">
            <h3>
              <FolderSearch size={17} /> 匹配文件（{result.matched_count}）
            </h3>
            {(result.documents ?? []).map((file) => (
              <div className="ws-match" key={file.location.document_id}>
                <div>
                  <strong>{file.location.filename}</strong>
                  <small>
                    {file.location.visibility === "public"
                      ? "公共知识库"
                      : "私人知识库"}
                  </small>
                </div>
                <code>{file.location.logical_path}</code>
                {file.matches.map((item) => (
                  <EvidenceCard
                    key={item.evidence_id}
                    item={item}
                    open={onOpen}
                  />
                ))}
              </div>
            ))}
          </section>
        ) : (
          <>
            <section className="ws-answer">
              <h3>综合回答</h3>
              {result.claims?.length ? (
                result.claims.map((claim) => (
                  <p key={claim.text}>
                    {claim.kind === "inference" && (
                      <small className="ws-inference">推断</small>
                    )}
                    {claim.text}
                    {claim.evidence_ids.map((id) => {
                      const index = sources.findIndex(
                        (source) => source.evidence_id === id,
                      )
                      const source = sources[index]
                      return (
                        source && (
                          <button
                            type="button"
                            className="ws-citation-number"
                            key={id}
                            aria-label={`定位引用 ${index + 1}`}
                            onClick={() => onOpen(source.location)}
                          >
                            [{index + 1}]
                          </button>
                        )
                      )
                    })}
                  </p>
                ))
              ) : (
                <p>{result.answer}</p>
              )}
            </section>
            <section className="ws-evidence">
              <h3>
                <FileText size={16} /> 引用来源（{sources.length}）
              </h3>
              {sources.map((source, index) => (
                <EvidenceCard
                  key={source.evidence_id}
                  item={source}
                  open={onOpen}
                  number={index + 1}
                />
              ))}
            </section>
            {!!result.related_documents?.length && (
              <section className="ws-evidence">
                <h3>
                  <FolderSearch size={16} /> 相关文档
                </h3>
                {result.related_documents.map((doc) => (
                  <button
                    className="ws-subtle ws-related-file"
                    key={doc.document_id}
                    type="button"
                    onClick={() => onOpen({ ...doc, anchor: null })}
                  >
                    {doc.filename}
                    <ArrowUpRight size={14} />
                  </button>
                ))}
              </section>
            )}
          </>
        ))}
    </div>
  )
}
