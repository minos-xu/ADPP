import { useState } from "react"
import type { ReactNode } from "react"
import {
  Archive,
  Check,
  ChevronDown,
  CircleAlert,
  Download,
  Ellipsis,
  FileText,
  FolderClosed,
  LoaderCircle,
  PanelLeftClose,
  Pin,
  PinOff,
  RotateCw,
  Search,
  Trash2,
  Upload,
} from "lucide-react"
import type { DocumentPublic } from "@/client"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

export function FormatIcon({ document }: { document: DocumentPublic }) {
  const pdf = document.content_type === "application/pdf"
  const word = document.content_type.includes("wordprocessingml")
  return (
    <span
      className={
        "ws-file-icon " + (pdf ? "is-pdf" : word ? "is-docx" : "is-markdown")
      }
      aria-hidden="true"
    >
      <FileText size={15} />
      <span>{pdf ? "PDF" : word ? "W" : "M"}</span>
    </span>
  )
}

export function FileStatus({ document }: { document: DocumentPublic }) {
  if (document.status === "pending" || document.status === "running") {
    return (
      <span
        className="ws-status is-pending"
        title="正在处理"
        aria-label="正在处理"
      >
        <LoaderCircle size={15} />
      </span>
    )
  }
  if (document.status === "failed" || document.rag_index_status === "failed") {
    const label = document.status === "failed" ? "文档处理失败" : "索引失败"
    return (
      <span className="ws-status is-failed" title={label} aria-label={label}>
        <CircleAlert size={15} />
      </span>
    )
  }
  const indexed = document.rag_index_status === "ready"
  const label = indexed ? "索引就绪" : "处理完成，尚未索引"
  return (
    <span
      className={"ws-status " + (indexed ? "is-ready" : "is-pending")}
      title={label}
      aria-label={label}
    >
      <Check size={14} />
    </span>
  )
}

type Actions = {
  onOpen: (doc: DocumentPublic) => void
  onPin: (doc: DocumentPublic, pinned: boolean) => void
  onDownload: (doc: DocumentPublic) => void
  onRetry: (doc: DocumentPublic) => void
  onDelete: (doc: DocumentPublic) => void
}

export function DocumentRow({
  document,
  active,
  pinned,
  admin,
  actions,
}: {
  document: DocumentPublic
  active?: boolean
  pinned: boolean
  admin: boolean
  actions: Actions
}) {
  const maintain = document.visibility === "private" || admin
  return (
    <div className={"ws-document-row" + (active ? " is-active" : "")}>
      <button
        type="button"
        className="ws-document-title"
        onClick={() => actions.onOpen(document)}
        title={document.filename}
      >
        <FormatIcon document={document} />
        <span>{document.filename}</span>
      </button>
      {pinned && <Pin className="ws-row-pin" size={14} aria-label="已固定" />}
      <FileStatus document={document} />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            className="ws-icon ws-row-menu"
            aria-label={document.filename + " 的操作"}
          >
            <Ellipsis size={16} />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => actions.onPin(document, !pinned)}>
            {pinned ? <PinOff /> : <Pin />}
            {pinned ? "取消固定" : "固定文档"}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => actions.onDownload(document)}>
            <Download />
            下载原文件
          </DropdownMenuItem>
          {maintain && document.status === "failed" && (
            <DropdownMenuItem onSelect={() => actions.onRetry(document)}>
              <RotateCw />
              重新处理
            </DropdownMenuItem>
          )}
          {maintain && (
            <DropdownMenuItem
              onSelect={() => actions.onDelete(document)}
              disabled={document.status === "running"}
            >
              <Trash2 />
              删除文档
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}

function Group({
  title,
  icon,
  items,
  render,
}: {
  title: string
  icon: ReactNode
  items: DocumentPublic[]
  render: (doc: DocumentPublic) => ReactNode
}) {
  const [expanded, setExpanded] = useState(true)
  return (
    <section className="ws-library-group">
      <button
        type="button"
        className="ws-group-title"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        {icon}
        <span>{title}</span>
        <small>{items.length}</small>
        <ChevronDown size={15} className={expanded ? "" : "is-closed"} />
      </button>
      {expanded &&
        (items.length ? (
          items.map(render)
        ) : (
          <p className="ws-list-empty">暂无文档</p>
        ))}
    </section>
  )
}

export function DocumentSidebar({
  items,
  pinned,
  active,
  total,
  admin,
  search,
  onSearch,
  onUpload,
  onCollapse,
  loading,
  error,
  retry,
  hasMore,
  loadMore,
  actions,
}: {
  items: DocumentPublic[]
  pinned: DocumentPublic[]
  active?: string
  total: number
  admin: boolean
  search: string
  onSearch: (s: string) => void
  onUpload: () => void
  onCollapse: () => void
  loading: boolean
  error?: string
  retry: () => void
  hasMore: boolean
  loadMore: () => void
  actions: Actions
}) {
  const pinnedIds = new Set(pinned.map((doc) => doc.id))
  const render = (doc: DocumentPublic) => (
    <DocumentRow
      key={doc.id}
      document={doc}
      active={doc.id === active}
      pinned={pinnedIds.has(doc.id)}
      admin={admin}
      actions={actions}
    />
  )
  return (
    <aside className="ws-sidebar ws-panel" aria-label="文档库">
      <div className="ws-side-head">
        <h2>
          <Archive size={19} /> 文档库
        </h2>
        <button
          type="button"
          className="ws-icon"
          aria-label="折叠文档库"
          title="折叠文档库"
          onClick={onCollapse}
        >
          <PanelLeftClose size={18} />
        </button>
      </div>
      <button
        type="button"
        className="ws-primary ws-upload-button"
        onClick={onUpload}
      >
        <Upload size={18} /> 上传文档
      </button>
      <label className="ws-search">
        <Search size={16} />
        <input
          placeholder="搜索文档名称"
          aria-label="搜索文档名称"
          value={search}
          onChange={(e) => onSearch(e.target.value)}
        />
      </label>
      <div className="ws-library-scroll">
        <Group
          title="固定文档"
          icon={<Pin size={16} />}
          items={pinned}
          render={render}
        />
        {loading ? (
          <p className="ws-list-empty">正在加载文档…</p>
        ) : error ? (
          <div className="ws-list-empty" role="alert">
            {error}{" "}
            <button type="button" onClick={retry}>
              重试
            </button>
          </div>
        ) : (
          <>
            <Group
              title="私人知识库"
              icon={<FolderClosed size={17} />}
              items={items.filter((doc) => doc.visibility === "private")}
              render={render}
            />
            <Group
              title="公共知识库"
              icon={<FolderClosed size={17} />}
              items={items.filter((doc) => doc.visibility === "public")}
              render={render}
            />
            {hasMore && (
              <button
                type="button"
                className="ws-subtle ws-more"
                onClick={loadMore}
              >
                加载更多
              </button>
            )}
          </>
        )}
      </div>
      <footer>
        <Archive size={15} /> {search ? "匹配" : "共"} {total} 份可访问文档
      </footer>
    </aside>
  )
}
