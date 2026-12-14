import { PenLine, X } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { codePoints } from "./anchors"

export function NotePopover({
  quote,
  position,
  pageOnly,
  dismiss,
  save,
  saving,
  error,
}: {
  quote: string
  pageOnly?: boolean
  position: { left: number; top: number }
  dismiss: () => void
  save: (content: string) => void
  saving: boolean
  error?: string
}) {
  const [content, setContent] = useState("")
  const input = useRef<HTMLTextAreaElement>(null)
  useEffect(() => input.current?.focus({ preventScroll: true }), [])
  const count = codePoints(content).length
  return (
    <form
      className="ws-note"
      aria-label="添加笔记"
      style={position}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !saving) dismiss()
      }}
      onSubmit={(event) => {
        event.preventDefault()
        if (content.trim() && count <= 8000 && !saving) save(content)
      }}
    >
      <header>
        <strong>
          <PenLine size={17} /> 添加笔记
        </strong>
        <button
          type="button"
          className="ws-icon"
          aria-label="关闭笔记"
          disabled={saving}
          onClick={dismiss}
        >
          <X size={17} />
        </button>
      </header>
      <blockquote>{quote}</blockquote>
      {pageOnly && <small>此笔记保存为页级定位。</small>}
      <textarea
        ref={input}
        aria-label="笔记内容"
        placeholder="写下阅读想法…"
        value={content}
        maxLength={16000}
        onChange={(event) => setContent(event.target.value)}
      />
      {error && (
        <p role="alert" className="ws-error">
          {error}
        </p>
      )}
      <footer>
        <small>{count} / 8000</small>
        <button
          type="submit"
          className="ws-primary"
          disabled={!content.trim() || count > 8000 || saving}
        >
          {saving ? "正在保存…" : "保存"}
        </button>
      </footer>
    </form>
  )
}
