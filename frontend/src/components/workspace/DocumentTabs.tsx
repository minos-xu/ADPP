import { FileText, Pin, Plus, X } from "lucide-react"
import type { DocumentPublic } from "@/client"

export function DocumentTabs({
  docs,
  pinned,
  active,
  onSelect,
  onClose,
  onLibrary,
}: {
  docs: DocumentPublic[]
  pinned: Set<string>
  active?: string
  onSelect: (doc: DocumentPublic) => void
  onClose: (id: string) => void
  onLibrary: () => void
}) {
  return (
    <div className="ws-tabs-bar">
      <div className="ws-tabs" role="tablist" aria-label="已打开文档">
        {docs.map((doc) => (
          <div
            key={doc.id}
            className={"ws-tab" + (doc.id === active ? " is-active" : "")}
          >
            <button
              type="button"
              role="tab"
              aria-selected={doc.id === active}
              onClick={() => onSelect(doc)}
              title={doc.filename}
            >
              {pinned.has(doc.id) ? <Pin size={15} /> : <FileText size={15} />}
              <span>{doc.filename}</span>
            </button>
            {!pinned.has(doc.id) && (
              <button
                type="button"
                className="ws-icon"
                aria-label={"关闭 " + doc.filename}
                onClick={() => onClose(doc.id)}
              >
                <X size={14} />
              </button>
            )}
          </div>
        ))}
      </div>
      <button
        type="button"
        className="ws-icon"
        aria-label="打开文档库"
        onClick={onLibrary}
      >
        <Plus size={18} />
      </button>
    </div>
  )
}
