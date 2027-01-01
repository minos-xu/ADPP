import { useEffect, useRef, useState } from "react"
import {
  ChevronDown,
  FolderSearch,
  Layers,
  LoaderCircle,
  PanelRightClose,
  Search,
  Send,
  Sparkles,
} from "lucide-react"
import type { DocumentLocation, DocumentPublic, RunDetail } from "@/client"
import { accessToken } from "@/lib/session"
import { AgentResults } from "./AgentResults"
import { agent, agentError } from "./api"

const examples = [
  "UMAP 论文中，UMAP 和 t-SNE 的运行速度有何差异？",
  "《桃花源记》中，村里人为什么来到桃花源？",
  "与 DBSCAN 相比，HDBSCAN 怎样处理不同密度的簇（clusters of varying densities）？",
  "《醉翁亭记》中，太守为什么自号醉翁？",
  "seaborn 会把数据值映射到哪些视觉属性？",
  "UMAP 能把新数据映射到已训练的嵌入空间（pretrained embedding space）吗？",
  "《岳阳楼记》中，古仁人何时忧、何时乐？",
  "HDBSCAN 支持哪种离群点检测（outlier detection）方法？",
  "《小石潭记》中，作者为什么没有久留？",
  "seaborn 的多面板图（multiple panels）可以用来比较哪些数据？"
]

type Scope = "all" | "private" | "public" | "selected"
const scopeOptions = [
  ["all", "全部可访问文档（公共库 + 我的私人库）"],
  ["private", "仅私人库"],
  ["public", "仅公共库"],
  ["selected", "手动指定文档"],
] as const

export function AssistantPanel({
  available,
  hasMore,
  loadMore,
  onCollapse,
  onOpen,
}: {
  available: DocumentPublic[]
  hasMore: boolean
  loadMore: () => void
  onCollapse: () => void
  onOpen: (location: DocumentLocation) => void
}) {
  const [tab, setTab] = useState<"search" | "locate">("search")
  const [scope, setScope] = useState<Scope>("all")
  const [pickerOpen, setPickerOpen] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const [query, setQuery] = useState("")
  const [pending, setPending] = useState(false)
  const [exampleIndex, setExampleIndex] = useState(0)
  const input = useRef<HTMLTextAreaElement>(null)
  const suggest = tab === "search" && (scope === "all" || scope === "public")
  const example = examples[exampleIndex]
  const canFill = suggest && !pending && !query
  function fillExample() {
    if (!canFill) return
    setQuery(example)
    input.current?.focus()
  }
  const [matchMode, setMatchMode] = useState<"adaptive" | "literal">("adaptive")
  const [run, setRun] = useState<RunDetail>()
  const [error, setError] = useState("")
  const request = useRef<AbortController>(null)
  useEffect(() => () => request.current?.abort(), [])
  const ids = selected
  const disabled =
    pending || !query.trim() || (scope === "selected" && !ids.length)

  async function submit() {
    if (disabled || request.current) return
    const controller = new AbortController()
    const token = accessToken()
    request.current = controller
    setPending(true)
    setRun(undefined)
    setError("")
    try {
      const result = await agent.run(
        tab,
        {
          query: query.trim(),
          scope: scope === "selected" ? "custom" : scope,
          document_ids: scope === "selected" ? ids : undefined,
          match_mode: tab === "locate" ? matchMode : "adaptive",
        },
        controller.signal,
      )
      if (!controller.signal.aborted && token === accessToken()) {
        setRun(result)
        if (suggest && result.status === "ok") {
          setExampleIndex((n) => (n + 1) % examples.length)
          setQuery("")
          requestAnimationFrame(() => {
            if (document.activeElement === document.body)
              input.current?.focus({ preventScroll: true })
          })
        }
      }
    } catch (cause) {
      if (!controller.signal.aborted && token === accessToken())
        setError(agentError(cause))
    } finally {
      if (request.current === controller) {
        request.current = null
        if (!controller.signal.aborted && token === accessToken())
          setPending(false)
      }
    }
  }

  function changeTab(mode: typeof tab) {
    setTab(mode)
    setRun(undefined)
    setError("")
  }
  return (
    <aside className="ws-assistant ws-panel" aria-label="AI 助手">
      <div className="ws-side-head">
        <h2>
          <Sparkles size={20} /> AI 助手
        </h2>
        <button
          type="button"
          className="ws-icon"
          aria-label="折叠 AI 助手"
          onClick={onCollapse}
        >
          <PanelRightClose size={18} />
        </button>
      </div>
      <div className="ws-assistant-scroll">
        <div className="ws-assist-tabs" role="group" aria-label="助手模式">
          <button
            type="button"
            aria-pressed={tab === "search"}
            disabled={pending}
            onClick={() => changeTab("search")}
          >
            <Search size={17} /> 智能搜索
          </button>
          <button
            type="button"
            aria-pressed={tab === "locate"}
            disabled={pending}
            onClick={() => changeTab("locate")}
          >
            <FolderSearch size={17} /> 文件定位
          </button>
        </div>
        <label className="ws-scope-label">
          <Layers size={16} /> 检索范围
        </label>
        <div className="ws-select-wrap">
          <select
            aria-label="检索范围"
            value={scope}
            disabled={pending}
            onChange={(e) => {
              const next = scopeOptions.find(([key]) => key === e.target.value)
              if (next) setScope(next[0])
            }}
          >
            {scopeOptions.map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </div>
        {scope === "selected" && (
          <div
            className="ws-scope-picker"
            onKeyDown={(event) => {
              if (event.key === "Escape") setPickerOpen(false)
            }}
          >
            <button
              type="button"
              className="ws-subtle ws-scope-pick"
              aria-expanded={pickerOpen}
              onClick={() => setPickerOpen(!pickerOpen)}
            >
              选择文档 · 已选 {ids.length} / 20
            </button>
            {pickerOpen && (
              <div className="ws-scope-pop">
                <strong>可访问的文档</strong>
                <div className="ws-scope-options">
                  {available.map((doc) => (
                    <label key={doc.id}>
                      <input
                        type="checkbox"
                        checked={selected.includes(doc.id)}
                        disabled={
                          pending ||
                          (ids.length >= 20 && !selected.includes(doc.id))
                        }
                        onChange={(e) =>
                          setSelected(
                            e.target.checked
                              ? [...selected, doc.id]
                              : selected.filter((id) => id !== doc.id),
                          )
                        }
                      />
                      <span>{doc.filename}</span>
                      <small>
                        {doc.visibility === "public" ? "公共" : "私人"}
                      </small>
                    </label>
                  ))}
                  {available.length === 0 && <span>暂无可选文档</span>}
                </div>
                {!!ids.length && (
                  <button
                    type="button"
                    className="ws-subtle"
                    disabled={pending}
                    onClick={() => setSelected([])}
                  >
                    清空选择
                  </button>
                )}
                {hasMore && (
                  <button
                    type="button"
                    className="ws-subtle"
                    onClick={loadMore}
                  >
                    加载更多
                  </button>
                )}
              </div>
            )}
          </div>
        )}
        {tab === "locate" && (
          <label className="ws-locate-mode">
            匹配方式
            <select
              aria-label="匹配方式"
              disabled={pending}
              value={matchMode}
              onChange={(event) =>
                setMatchMode(
                  event.target.value === "literal" ? "literal" : "adaptive",
                )
              }
            >
              <option value="adaptive">混合检索</option>
              <option value="literal">精确字面匹配</option>
            </select>
          </label>
        )}
        <form
          className="ws-composer"
          onSubmit={(event) => {
            event.preventDefault()
            void submit()
          }}
        >
          <textarea
            ref={input}
            onKeyDown={(event) => {
              if (canFill && event.key === "Tab" && !event.shiftKey &&
                  !event.altKey && !event.ctrlKey && !event.metaKey &&
                  !event.nativeEvent.isComposing && !event.repeat) {
                event.preventDefault()
                fillExample()
              }
            }}
            aria-label={tab === "search" ? "搜索问题" : "文件定位条件"}
            placeholder={
              tab === "search"
                ? suggest ? example : "想了解这些文档中的什么？"
                : matchMode === "literal"
                  ? "输入要在正文中精确匹配的词句…"
                  : "描述需要查找的文件或内容…"
            }
            value={query}
            maxLength={500}
            disabled={pending}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div>
            {canFill && (
              <button type="button" className="ws-fill-example" onClick={fillExample}
                aria-label={"填入示例问题：" + example}>
                <kbd>Tab</kbd> 填入示例
              </button>
            )}
            <span>{query.length} / 500</span>
            <button
              type="submit"
              disabled={disabled}
              className="ws-primary"
              aria-label="提交检索"
            >
              {pending ? (
                <LoaderCircle size={17} className="ws-spin" />
              ) : (
                <Send size={17} />
              )}
            </button>
          </div>
        </form>
        {run && !query && suggest && run.status === "ok" && (
          <p className="ws-answered-query">{run.query}</p>
        )}
        {pending && (
          <p className="ws-assist-status" role="status">
            正在检索文档…
          </p>
        )}
        {scope === "selected" && ids.length === 0 && (
          <p className="ws-agent-coverage">请选择 1～20 份文档。</p>
        )}
        {error && (
          <p className="ws-agent-notice" role="alert">
            {error}
          </p>
        )}
        {run && <AgentResults run={run} onOpen={onOpen} />}
      </div>
    </aside>
  )
}
