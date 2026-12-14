import {
  ChevronLeft,
  ChevronRight,
  Download,
  Maximize,
  Minus,
  PenLine,
  Plus,
  Search,
} from "lucide-react"
import { type ReactNode, useState } from "react"

export function ReaderToolbar({
  pdf,
  page,
  pages,
  goToPage,
  zoom,
  setZoom,
  search,
  setSearch,
  matches,
  nextMatch,
  fullScreen,
  download,
  noteSelecting,
  toggleNoteSelection,
  notes,
}: {
  pdf: boolean
  page: number
  pages: number
  goToPage: (page: number) => void
  zoom: number
  setZoom: (zoom: number) => void
  search: string
  setSearch: (text: string) => void
  matches: number | null
  nextMatch: () => void
  fullScreen: () => void
  download: () => void
  noteSelecting: boolean
  toggleNoteSelection: () => void
  notes: ReactNode
}) {
  const [editing, setEditing] = useState(false)
  const [pageDraft, setPageDraft] = useState<string | null>(null)
  function jump() {
    if (pageDraft !== null && Number.isInteger(Number(pageDraft)))
      goToPage(Number(pageDraft))
    setPageDraft(null)
  }
  return (
    <div className="ws-toolbar">
      <div className="ws-tool-row">
        {pdf && (
          <div className="ws-paging">
            <button
              type="button"
              className="ws-icon"
              disabled={page <= 1}
              aria-label="上一页"
              onClick={() => goToPage(page - 1)}
            >
              <ChevronLeft size={18} />
            </button>
            <input
              aria-label="当前页码"
              disabled={!pages}
              inputMode="numeric"
              value={pageDraft ?? (pages ? page : "")}
              onChange={(e) => setPageDraft(e.target.value)}
              onBlur={jump}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  jump()
                  e.currentTarget.blur()
                }
              }}
            />
            <span>
              <span className="sr-only">总页数 </span>/ {pages || "–"}
            </span>
            <button
              type="button"
              className="ws-icon"
              aria-label="下一页"
              onClick={() => goToPage(page + 1)}
              disabled={!pages || page >= pages}
            >
              <ChevronRight size={18} />
            </button>
          </div>
        )}
        <div className="ws-zoom">
          <button
            type="button"
            className="ws-icon"
            aria-label="缩小"
            disabled={zoom <= 60}
            onClick={() => setZoom(zoom - 10)}
          >
            <Minus size={16} />
          </button>
          <button
            type="button"
            className="ws-zoom-value"
            aria-label="重置缩放"
            onClick={() => setZoom(100)}
          >
            {zoom}%
          </button>
          <button
            type="button"
            className="ws-icon"
            aria-label="放大"
            disabled={zoom >= 170}
            onClick={() => setZoom(zoom + 10)}
          >
            <Plus size={16} />
          </button>
        </div>
        <button
          type="button"
          className="ws-select-mode"
          aria-label="划线笔记"
          aria-pressed={noteSelecting}
          title={noteSelecting ? "退出划线笔记" : "选择原文添加笔记"}
          onClick={toggleNoteSelection}
        >
          <PenLine size={16} />
          <span>{noteSelecting ? "选字中" : "划线笔记"}</span>
        </button>
        <div className="ws-toolbar-end">
          {notes}
          <button
            type="button"
            className="ws-icon"
            aria-label="文档内搜索"
            aria-expanded={editing}
            title="文档内搜索"
            onClick={() => {
              setEditing(!editing)
              if (editing) setSearch("")
            }}
          >
            <Search size={18} />
          </button>
          <button
            type="button"
            className="ws-icon"
            aria-label="全屏阅读"
            title="全屏阅读"
            onClick={fullScreen}
          >
            <Maximize size={17} />
          </button>
          <button
            type="button"
            className="ws-icon"
            aria-label="下载原文件"
            title="下载原文件"
            onClick={download}
          >
            <Download size={18} />
          </button>
        </div>
      </div>
      {editing && (
        <form
          className="ws-find"
          onSubmit={(e) => {
            e.preventDefault()
            nextMatch()
          }}
        >
          <Search size={15} />
          <input
            aria-label="文档内搜索词"
            placeholder="查找文字…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            maxLength={120}
          />
          <span>
            {search.trim()
              ? matches === null
                ? "搜索中…"
                : matches + (pdf ? " 页命中" : " 块命中")
              : ""}
          </span>
          <button type="submit" className="ws-subtle" disabled={!matches}>
            下一个
          </button>
        </form>
      )}
    </div>
  )
}
