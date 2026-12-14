import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { X } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import type { Anchor, NotePublic, NoteUpdate } from "@/client"
import { anchorDraft, anchorLabel, codePoints } from "./anchors"
import { noteError, notes, notesKey } from "./api"

export function NotesPanel({
  id,
  onClose,
  locate,
  focusedNote,
  noteSelecting,
  toggleNoteSelection,
}: {
  id: string
  focusedNote?: NotePublic
  noteSelecting: boolean
  toggleNoteSelection: () => void
  onClose: () => void
  locate: (anchor: Anchor, signal: AbortSignal, noteId: string) => Promise<void>
}) {
  const [offset, setOffset] = useState(0)
  const [edit, setEdit] = useState<{ note: NotePublic; content: string }>()
  const [remove, setRemove] = useState<string>()
  const [replacement, setReplacement] = useState<{
    note: NotePublic
    anchor: Anchor
  }>()
  const [feedback, setFeedback] = useState<{ id: string; text: string }>()
  const controller = useRef<AbortController | null>(null)
  const panel = useRef<HTMLElement>(null)
  const focusedId = focusedNote?.id
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: [...notesKey(id), offset],
    queryFn: ({ signal }) => notes.list(id, offset, signal),
  })
  const batch = query.error ? undefined : query.data
  const displayed = batch?.data || []
  const rows = focusedNote
    ? [focusedNote, ...displayed.filter((note) => note.id !== focusedNote.id)]
    : displayed

  useEffect(() => () => controller.current?.abort(), [])
  useEffect(() => {
    if (focusedId) panel.current?.scrollTo(0, 0)
  }, [focusedId])

  const change = useMutation({
    mutationFn: async ({
      noteId,
      body,
    }: {
      noteId: string
      body?: NoteUpdate
    }) => {
      if (body) await notes.update(id, noteId, body)
      else await notes.remove(id, noteId)
    },
    onSuccess: (_, { noteId, body }) => {
      setEdit(undefined)
      setRemove(undefined)
      setReplacement(undefined)
      setFeedback(body ? { id: noteId, text: "笔记已更新。" } : undefined)
      if (!body && query.data?.data.length === 1 && offset > 0)
        setOffset(offset - 20)
      void queryClient.invalidateQueries({ queryKey: notesKey(id) })
    },
    onError: (error, { noteId }) =>
      setFeedback({ id: noteId, text: noteError(error) }),
  })

  async function jump(note: NotePublic) {
    controller.current?.abort()
    const request = new AbortController()
    controller.current = request
    setReplacement(undefined)
    setFeedback({ id: note.id, text: "正在核对原文位置…" })
    try {
      const anchor = await notes.resolve(
        id,
        anchorDraft(note.anchor),
        request.signal,
      )
      if (request.signal.aborted) return
      if (anchor.position) await locate(anchor, request.signal, note.id)
      if (request.signal.aborted) return
      if (
        anchor.resolution === "exact" &&
        anchor.text_revision !== note.anchor.text_revision
      )
        setReplacement({ note, anchor })
      const text =
        anchor.resolution === "ambiguous"
          ? "摘录有多处匹配，无法确定具体选区。"
          : anchor.resolution === "segment_only"
            ? "已定位到原文块，无法核对具体选区。"
            : anchor.resolution === "exact"
              ? "已定位到" + anchorLabel(anchor) + "。"
              : "原文版本发生变化，无法恢复此位置。"
      setFeedback({ id: note.id, text })
    } catch (error) {
      if (!request.signal.aborted)
        setFeedback({ id: note.id, text: noteError(error) })
    }
  }

  return (
    <aside ref={panel} className="ws-notes-panel" aria-label="我的笔记">
      <header>
        <strong>我的笔记</strong>
        <div className="ws-note-actions">
          <button
            type="button"
            className="ws-subtle"
            aria-pressed={noteSelecting}
            onClick={toggleNoteSelection}
          >
            {noteSelecting ? "退出选字" : "新建笔记"}
          </button>
          <button
            type="button"
            className="ws-icon"
            aria-label="关闭我的笔记"
            onClick={onClose}
          >
            <X size={17} />
          </button>
        </div>
      </header>
      {query.isPending && <output>正在载入笔记…</output>}
      {query.error && (
        <p role="alert">
          {noteError(query.error)}{" "}
          <button
            type="button"
            className="ws-subtle"
            onClick={() => void query.refetch()}
          >
            重试
          </button>
        </p>
      )}
      {noteSelecting ? (
        <p>选中原文中的文字即可添加笔记。</p>
      ) : (
        batch?.count === 0 && <p>点击「新建笔记」后选中原文。</p>
      )}
      {rows.map((note) => (
        <article key={note.id}>
          <small>{anchorLabel(note.anchor)}</small>
          <blockquote>{note.selected_text}</blockquote>
          {edit?.note.id === note.id ? (
            <form
              onSubmit={(event) => {
                event.preventDefault()
                if (
                  !edit.content.trim() ||
                  codePoints(edit.content).length > 8000 ||
                  change.isPending
                )
                  return
                change.mutate({
                  noteId: note.id,
                  body: {
                    expected_updated_at: edit.note.updated_at,
                    note_content: edit.content,
                  },
                })
              }}
            >
              <textarea
                aria-label="编辑笔记内容"
                maxLength={16000}
                value={edit.content}
                onChange={(event) =>
                  setEdit({ ...edit, content: event.target.value })
                }
              />
              <div className="ws-note-actions">
                <button
                  type="submit"
                  className="ws-primary"
                  disabled={
                    change.isPending ||
                    !edit.content.trim() ||
                    codePoints(edit.content).length > 8000
                  }
                >
                  保存
                </button>
                <button
                  type="button"
                  className="ws-subtle"
                  disabled={change.isPending}
                  onClick={() => setEdit(undefined)}
                >
                  取消
                </button>
                {change.isError && feedback?.id === note.id && (
                  <button
                    type="button"
                    className="ws-subtle"
                    onClick={() => {
                      setEdit(undefined)
                      setFeedback(undefined)
                      void query.refetch()
                    }}
                  >
                    重新载入
                  </button>
                )}
              </div>
            </form>
          ) : (
            <p className="ws-note-content">{note.note_content}</p>
          )}
          <div className="ws-note-actions">
            <button
              type="button"
              className="ws-subtle"
              onClick={() => void jump(note)}
            >
              定位原文
            </button>
            {edit?.note.id !== note.id && (
              <button
                type="button"
                className="ws-subtle"
                disabled={change.isPending}
                onClick={() => {
                  setFeedback(undefined)
                  setEdit({ note, content: note.note_content })
                }}
              >
                编辑
              </button>
            )}
            <button
              type="button"
              className="ws-subtle"
              disabled={change.isPending}
              onClick={() => setRemove(note.id)}
            >
              删除
            </button>
          </div>
          {remove === note.id && (
            <div className="ws-note-actions">
              <span>删除这条笔记？</span>
              <button
                type="button"
                className="ws-danger"
                disabled={change.isPending}
                onClick={() => change.mutate({ noteId: note.id })}
              >
                确认删除
              </button>
              <button
                type="button"
                className="ws-subtle"
                disabled={change.isPending}
                onClick={() => setRemove(undefined)}
              >
                取消
              </button>
            </div>
          )}
          {feedback?.id === note.id && <output>{feedback.text}</output>}
          {replacement?.note.id === note.id && (
            <button
              type="button"
              className="ws-subtle"
              disabled={change.isPending}
              onClick={() =>
                change.mutate({
                  noteId: note.id,
                  body: {
                    expected_updated_at: replacement.note.updated_at,
                    anchor: anchorDraft(replacement.anchor),
                  },
                })
              }
            >
              确认更新原文位置
            </button>
          )}
        </article>
      ))}
      {(offset > 0 || (query.data?.count ?? 0) > offset + 20) && (
        <div className="ws-note-actions">
          <button
            type="button"
            className="ws-subtle"
            disabled={offset === 0 || change.isPending}
            onClick={() => setOffset(offset - 20)}
          >
            上一页
          </button>
          <button
            type="button"
            className="ws-subtle"
            disabled={
              (query.data?.count ?? 0) <= offset + 20 || change.isPending
            }
            onClick={() => setOffset(offset + 20)}
          >
            下一页
          </button>
        </div>
      )}
    </aside>
  )
}
