import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { BookOpen, FileWarning, LoaderCircle, NotebookPen } from "lucide-react"
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { toast } from "sonner"
import type {
  Anchor,
  AnchorDraft,
  DocumentLocation,
  DocumentPublic,
  NotePublic,
  ReadingPosition,
  ReadingSegment,
} from "@/client"
import { ApiError } from "@/client"
import {
  anchorDraft,
  codePoints,
  type NoteMark,
  selectedOffsets,
  trimReadingRange,
} from "./anchors"
import { documents, errorText, noteError, notes, notesKey } from "./api"
import { NotePopover } from "./NotePopover"
import { NotesPanel } from "./NotesPanel"
import { ReaderToolbar } from "./ReaderToolbar"
import { DocxReader } from "./readers/DocxReader"
import { MarkdownReader } from "./readers/MarkdownReader"
import { uniquePdfRange } from "./readers/pdfSelection"

const PdfReader = lazy(() => import("./readers/PdfReader"))

export function DocumentViewer({
  document,
  initialPosition,
  citation,
  onDownload,
  onMissing,
  onPosition,
}: {
  document: DocumentPublic
  initialPosition?: ReadingPosition | null
  citation?: { location: DocumentLocation; key: number }
  onDownload: () => void
  onMissing: () => void
  onPosition: (id: string, position: ReadingPosition) => void
}) {
  const id = document.id
  const isPdf = document.content_type === "application/pdf"
  const isWord = document.content_type.includes("wordprocessingml")
  const queryClient = useQueryClient()
  const [page, setPage] = useState(initialPosition?.page || 1)
  const [pdfJump, setPdfJump] = useState({ page: initialPosition?.page || 1 })
  const [pages, setPages] = useState(0)
  const [zoom, setZoom] = useState(100)
  const [search, setSearch] = useState("")
  const [pdfHits, setPdfHits] = useState<number[] | null>([])
  const [noteSelecting, setNoteSelecting] = useState(false)
  const [note, setNote] = useState<{
    draft: AnchorDraft
    range: Range
    left: number
    top: number
    pageOnly?: boolean
  }>()
  const [notesOpen, setNotesOpen] = useState(false)
  const [focusedNote, setFocusedNote] = useState<string>()
  const [source, setSource] = useState(false)
  const [location, setLocation] = useState<{
    anchor: Anchor
    segment?: ReadingSegment
    noteId?: string
  }>()
  const scroller = useRef<HTMLElement>(null)
  // Keep the original passage visible when focus moves to the textarea.
  useLayoutEffect(() => {
    if (!note || !CSS.highlights || typeof Highlight === "undefined") return
    const highlight = new Highlight(note.range)
    CSS.highlights.set("ws-note-draft", highlight)
    const selection = window.getSelection()
    if (selection && scroller.current?.contains(selection.anchorNode))
      selection.removeAllRanges()
    return () => {
      if (CSS.highlights.get("ws-note-draft") === highlight)
        CSS.highlights.delete("ws-note-draft")
    }
  }, [note])
  const selectionRequest = useRef<AbortController | null>(null)
  const clearNoteDraft = useCallback(() => {
    selectionRequest.current?.abort()
    setNote(undefined)
    const selection = window.getSelection()
    if (
      selection?.anchorNode &&
      scroller.current?.contains(selection.anchorNode)
    )
      selection.removeAllRanges()
  }, [])
  const create = useMutation({
    mutationFn: (body: { draft: AnchorDraft; content: string }) =>
      notes.create(id, { anchor: body.draft, note_content: body.content }),
    onSuccess: () => {
      clearNoteDraft()
      setFocusedNote(undefined)
      setLocation(undefined)
      void queryClient.invalidateQueries({ queryKey: notesKey(id) })
      toast.success("笔记已保存")
    },
  })
  const [section, setSection] = useState(initialPosition?.segment_id || "")
  const viewer = useRef<HTMLDivElement>(null)
  const restored = useRef(false)
  const lastFind = useRef(-1)
  const newest = useRef<string>("")
  const query = useInfiniteQuery({
    queryKey: ["reader", id],
    queryFn: ({ pageParam, signal }) =>
      documents.content(id, pageParam.offset, pageParam.revision, signal),
    initialPageParam: { offset: 0, revision: null } as {
      offset: number
      revision: string | null
    },
    getNextPageParam: (data) =>
      data.next_offset == null
        ? undefined
        : { offset: data.next_offset, revision: data.text_revision ?? null },
    refetchInterval: (request) =>
      request.state.data?.pages[0]?.status === "pending" ? 1400 : false,
    retry: (count, error) =>
      !(error instanceof ApiError && [404, 409].includes(error.status)) &&
      count < 1,
  })
  const { data, error, hasNextPage, fetchNextPage, isFetchingNextPage } = query
  const payload = data?.pages[0]
  const revision = payload?.text_revision
  const savedNotes = useQuery({
    queryKey: [...notesKey(id), "highlights"],
    enabled: payload?.status === "ready",
    queryFn: async ({ signal }) => {
      const result: NotePublic[] = []
      let offset = 0
      for (;;) {
        const batch = await notes.list(id, offset, signal, 100)
        result.push(...batch.data)
        offset += batch.data.length
        if (offset >= batch.count || !batch.data.length)
          return [...new Map(result.map((note) => [note.id, note])).values()]
      }
    },
  })
  const anchor =
    location?.anchor.text_revision === revision &&
    (!location?.noteId ||
      (notesOpen &&
        savedNotes.data?.some((note) => note.id === location.noteId)))
      ? location?.anchor
      : undefined
  const noteMarks = useMemo<NoteMark[]>(() => {
    if (savedNotes.error || error || !revision) return []
    return (savedNotes.data || []).flatMap((note) =>
      note.anchor.text_revision === revision &&
      ["exact", "segment_only"].includes(note.anchor.resolution)
        ? [
            {
              id: note.id,
              anchor: note.anchor,
              highlighted: notesOpen && note.id === focusedNote,
              open: () => {
                const selection = window.getSelection()
                if (
                  selection &&
                  !selection.isCollapsed &&
                  scroller.current?.contains(selection.anchorNode)
                )
                  return
                clearNoteDraft()
                setLocation(undefined)
                if (!isPdf && !isWord) setSource(true)
                setFocusedNote(note.id)
                setNotesOpen(true)
              },
            },
          ]
        : [],
    )
  }, [
    savedNotes.data,
    savedNotes.error,
    revision,
    error,
    clearNoteDraft,
    isPdf,
    isWord,
    notesOpen,
    focusedNote,
  ])
  const segments = useMemo(() => {
    const loaded = data?.pages.flatMap((batch) => batch.segments || []) || []
    const target = anchor && location?.segment
    if (!target || loaded.some((segment) => segment.id === target.id))
      return loaded
    return [...loaded, target].sort((left, right) => left.start - right.start)
  }, [anchor, data, location?.segment])
  const marksBySegment = useMemo(() => {
    const bySegment = new Map<string, NoteMark[]>()
    const indexes = new Map(segments.map((block, i) => [block.id, i]))
    for (const mark of noteMarks) {
      const { segment_id, start, end } = mark.anchor
      const index = indexes.get(segment_id)
      const group = bySegment.get(segment_id) || []
      group.push(mark)
      bySegment.set(segment_id, group)
      if (isPdf || index == null || start == null || end == null) continue
      const limit = segments[index].start + end
      for (let i = index + 1; i < segments.length; i++) {
        const block = segments[i]
        if (block.start >= limit) break
        const marks = bySegment.get(block.id) || []
        marks.push({
          ...mark,
          anchor: { ...mark.anchor, segment_id: block.id, start: 0, end: limit - block.start },
        })
        bySegment.set(block.id, marks)
      }
    }
    return bySegment
  }, [noteMarks, segments, isPdf])
  const needle = search.trim().toLocaleLowerCase()
  const hits = segments.filter(
    (segment) => needle && segment.text.toLocaleLowerCase().includes(needle),
  )
  const sectionExists = segments.some((segment) => segment.id === section)
  const onCount = useCallback((count: number) => {
    setPages(count)
    setPage((current) => Math.min(current, count))
  }, [])

  useEffect(() => {
    if (error instanceof ApiError && error.status === 404) onMissing()
  }, [error, onMissing])

  useEffect(() => () => selectionRequest.current?.abort(), [])

  useEffect(() => {
    if (!anchor || isPdf) return
    const block = scroller.current?.querySelector(
      `#${CSS.escape(anchor.segment_id)}`,
    )
    const mark =
      isWord || source ? block?.querySelector(".ws-anchor-mark") : null
    const target = mark || block
    target?.scrollIntoView({ block: "center" })
  }, [anchor, isPdf, isWord, source])

  useEffect(() => {
    if (isPdf || !hasNextPage || isFetchingNextPage || error) return
    if (needle || (!restored.current && section && !sectionExists))
      void fetchNextPage()
  }, [
    error,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isPdf,
    needle,
    section,
    sectionExists,
  ])

  useEffect(() => {
    if (isPdf || restored.current || !section || !sectionExists || !revision)
      return
    restored.current = true
    if (revision === initialPosition?.revision) {
      scroller.current
        ?.querySelector("#" + CSS.escape(section))
        ?.scrollIntoView({ block: "start" })
    } else {
      setSection("")
    }
  }, [initialPosition, isPdf, revision, section, sectionExists])

  useEffect(() => {
    if (
      !revision ||
      (isPdf && (!pages || page > pages)) ||
      (!isPdf && (!section || !sectionExists))
    )
      return
    const position = isPdf
      ? { revision, page }
      : { revision, segment_id: section }
    const key = JSON.stringify(position)
    if (newest.current === key) return
    const timer = window.setTimeout(() => {
      newest.current = key
      onPosition(id, position)
    }, 500)
    return () => window.clearTimeout(timer)
  }, [id, isPdf, onPosition, page, pages, revision, section, sectionExists])

  function changePage(next: number) {
    if (!pages) return
    selectionRequest.current?.abort()
    const target = Math.min(pages, Math.max(1, next))
    setPage(target)
    setPdfJump({ page: target })
    clearNoteDraft()
    setLocation(undefined)
  }

  function jumpSection(target: string) {
    restored.current = true
    setLocation(undefined)
    setSection(target)
    scroller.current
      ?.querySelector("#" + CSS.escape(target))
      ?.scrollIntoView({ block: "start" })
  }

  function nextMatch() {
    const size = isPdf ? pdfHits?.length || 0 : hits.length
    if (!size) return
    lastFind.current = (lastFind.current + 1) % size
    if (isPdf && pdfHits) changePage(pdfHits[lastFind.current])
    else jumpSection(hits[lastFind.current].id)
  }

  function trackScroll() {
    if (isPdf || !scroller.current) return
    const y = scroller.current.getBoundingClientRect().top + 20
    const blocks =
      scroller.current.querySelectorAll<HTMLElement>("[data-segment]")
    for (const block of blocks) {
      if (block.getBoundingClientRect().bottom >= y) {
        if (block.dataset.segment) setSection(block.dataset.segment)
        break
      }
    }
  }

  async function locate(target: Anchor, signal: AbortSignal, noteId?: string) {
    let segment: ReadingSegment | undefined
    if (!isPdf) {
      segment =
        revision === target.text_revision
          ? segments.find((entry) => entry.id === target.segment_id)
          : undefined
      if (!segment) {
        const result = await documents.segment(
          id,
          target.text_revision,
          target.segment_id,
          signal,
        )
        segment = result.segments?.[0]
        if (!segment) throw new Error("当前阅读快照缺少此原文块。")
      }
    }
    if (signal.aborted) return
    if (revision !== target.text_revision)
      void queryClient.resetQueries({ queryKey: ["reader", id], exact: true })
    if (!create.isPending) clearNoteDraft()
    restored.current = true
    setFocusedNote(noteId)
    setLocation({ anchor: target, segment, noteId })
    if (isPdf && target.position?.page != null) {
      setPage(target.position.page)
      setPdfJump({ page: target.position.page })
    } else if (segment) {
      setSection(segment.id)
      if (!isWord) setSource(true)
    }
  }

  const locateCitation = useEffectEvent(
    async (target: DocumentLocation, signal: AbortSignal) => {
      if (!target.anchor) {
        setLocation(undefined)
        return
      }
      try {
        const verified = await notes.resolve(
          id,
          anchorDraft(target.anchor),
          signal,
        )
        if (signal.aborted) return
        if (
          verified.text_revision !== target.text_revision ||
          !verified.position
        ) {
          setLocation(undefined)
          toast.info("原文版本或位置已变化，已打开文档。")
          return
        }
        await locate(verified, signal)
      } catch (cause) {
        if (!signal.aborted) {
          setLocation(undefined)
          toast.error(errorText(cause))
        }
      }
    },
  )

  useEffect(() => {
    if (!citation) return
    const controller = new AbortController()
    void locateCitation(citation.location, controller.signal)
    return () => controller.abort()
  }, [citation])

  async function selection() {
    if (!noteSelecting) return
    const selected = window.getSelection()
    const quote = selected?.toString().trim()
    const bounds = viewer.current?.getBoundingClientRect()
    if (
      !quote ||
      !bounds ||
      !selected?.rangeCount ||
      !revision ||
      create.isPending
    )
      return
    const range = selected.getRangeAt(0).cloneRange()
    if (!scroller.current?.contains(range.commonAncestorContainer)) return
    selectionRequest.current?.abort()
    if (codePoints(quote).length > 2000) {
      toast.info("请选择不超过 2000 字的原文。")
      return
    }
    function selectedBlock(node: Node, selector: string) {
      const element = node instanceof Element ? node : node.parentElement
      return element?.closest<HTMLElement>(selector)
    }
    if (!isPdf && !trimReadingRange(range, scroller.current)) return
    const rect = range.getBoundingClientRect()
    const position = {
      left: Math.max(8, Math.min(rect.left - bounds.left, bounds.width - 318)),
      top: Math.max(
        50,
        Math.min(rect.bottom - bounds.top + 8, bounds.height - 275),
      ),
    }
    if (!isPdf) {
      const first = selectedBlock(range.startContainer, "[data-segment]")
      const last = selectedBlock(range.endContainer, "[data-segment]")
      const segment = segments.find((entry) => entry.id === first?.id)
      const tail = segments.find((entry) => entry.id === last?.id)
      const offsets = segment && tail && selectedOffsets(range, segments, segment, tail)
      if (offsets && offsets.end - offsets.start > 2000) {
        toast.info("请选择不超过 2000 字的原文。")
        return
      }
      if (!segment || !offsets?.quote.trim()) {
        toast.info(
          isWord || source
            ? "请重新选择原文文字。"
            : "请切换到 Markdown 源文后选择这段文字。",
        )
        return
      }
      create.reset()
      setNote({
        ...position,
        range,
        draft: { text_revision: revision, segment_id: segment.id, ...offsets },
      })
      return
    }
    const first = selectedBlock(range.startContainer, "[data-pdf-page]")
    const last = selectedBlock(range.endContainer, "[data-pdf-page]")
    if (!first || first !== last) {
      toast.info("请在同一 PDF 页面内选择文字。")
      return
    }
    const selectedPage = Number(first.dataset.pdfPage)
    const draft = {
      text_revision: revision,
      segment_id: "page-" + selectedPage,
      quote,
    }
    const domRange = uniquePdfRange(first, quote)
    const request = new AbortController()
    selectionRequest.current = request
    try {
      const resolved = await notes.resolve(id, draft, request.signal)
      if (request.signal.aborted) return
      if (
        resolved.text_revision !== revision ||
        resolved.position?.page !== selectedPage
      ) {
        toast.info("阅读快照已更新，请重新选择原文。")
        return
      }
      const pageOnly = resolved.resolution !== "exact" || !domRange
      create.reset()
      setNote({
        ...position,
        range,
        draft: pageOnly ? { ...draft, page_only: true } : anchorDraft(resolved),
        pageOnly,
      })
    } catch (reason) {
      if (!request.signal.aborted) toast.error(noteError(reason))
    }
  }

  async function toggleFullScreen() {
    if (window.document.fullscreenElement)
      await window.document.exitFullscreen()
    else await viewer.current?.requestFullscreen()
  }

  function toggleNoteSelection() {
    clearNoteDraft()
    if (!noteSelecting && !isPdf && !isWord) setSource(true)
    setNoteSelecting(!noteSelecting)
  }

  function closeNotes() {
    setNotesOpen(false)
    setFocusedNote(undefined)
    setLocation((current) => (current?.noteId ? undefined : current))
  }

  const empty =
    payload?.status === "empty"
      ? "没有可提取的文字。"
      : payload?.status === "failed"
        ? "正文提取失败。"
        : payload?.status === "unavailable"
          ? "该历史文档尚未生成阅读快照。"
          : "正在准备阅读内容…"
  return (
    <div className="ws-viewer" ref={viewer}>
      <ReaderToolbar
        pdf={isPdf}
        page={page}
        pages={pages}
        goToPage={changePage}
        zoom={zoom}
        setZoom={setZoom}
        search={search}
        setSearch={(text) => {
          lastFind.current = -1
          setSearch(text)
        }}
        matches={
          isPdf
            ? pdfHits === null
              ? null
              : pdfHits.length
            : isFetchingNextPage && needle
              ? null
              : hits.length
        }
        nextMatch={nextMatch}
        fullScreen={() => {
          void toggleFullScreen().catch(() => undefined)
        }}
        download={onDownload}
        noteSelecting={noteSelecting}
        toggleNoteSelection={toggleNoteSelection}
        notes={
          <button
            type="button"
            className="ws-icon"
            aria-label="我的笔记"
            title="我的笔记"
            aria-expanded={notesOpen}
            onClick={() => {
              if (notesOpen) closeNotes()
              else setNotesOpen(true)
            }}
          >
            <NotebookPen size={18} />
          </button>
        }
      />
      {!isPdf && segments.length > 0 && (
        <div className="ws-position-bar">
          <label>
            {isWord ? "段落定位" : "正文定位"}{" "}
            <select
              value={sectionExists ? section : ""}
              onChange={(event) => {
                if (event.target.value) jumpSection(event.target.value)
              }}
            >
              <option value="">选择位置</option>
              {segments.map((segment) => (
                <option value={segment.id} key={segment.id}>
                  {segment.paragraph
                    ? "段落 " + segment.paragraph + " · "
                    : segment.table
                      ? "表 " + segment.table + " · "
                      : "行 " + segment.source_line + " · "}
                  {segment.text.replace(/\s+/g, " ").slice(0, 55)}
                </option>
              ))}
            </select>
          </label>
          {!isWord && (
            <button
              type="button"
              className="ws-subtle"
              aria-pressed={source}
              onClick={() => {
                setSource(!source)
                clearNoteDraft()
              }}
            >
              {source ? "Markdown 预览" : "Markdown 源文"}
            </button>
          )}
          {payload?.truncated && <small>正文快照已截断，可下载完整原文</small>}
        </div>
      )}
      <section
        className={"ws-reader-scroll" + (isPdf ? " ws-reader-continuous" : "")}
        aria-label="原文"
        ref={scroller}
        data-note-selecting={noteSelecting}
        data-note-focused={notesOpen && !!focusedNote}
        tabIndex={isPdf ? 0 : undefined}
        onMouseDown={(event) => {
          if (event.button === 0 && noteSelecting && !create.isPending) {
            selectionRequest.current?.abort()
            setNote(undefined)
            setFocusedNote(undefined)
            setLocation((current) => (current?.noteId ? undefined : current))
          }
        }}
        onMouseUp={(event) => {
          if (event.button === 0) void selection()
        }}
        onKeyUp={(event) => {
          if (event.shiftKey) void selection()
        }}
        onScroll={trackScroll}
      >
        {isPdf ? (
          <Suspense
            fallback={
              <div className="ws-reader-state">
                <LoaderCircle className="ws-spin" /> 初始化 PDF 阅读器…
              </div>
            }
          >
            <PdfReader
              id={id}
              jump={pdfJump}
              zoom={zoom}
              search={needle}
              anchor={anchor}
              marks={marksBySegment}
              onPages={onCount}
              onPageChange={setPage}
              onMatches={setPdfHits}
              onMissing={onMissing}
            />
            {payload?.status === "empty" && (
              <p className="ws-pdf-caption">
                该 PDF 没有可提取的文本。可以浏览原始页面。
              </p>
            )}
            {(payload?.status === "unavailable" ||
              payload?.status === "failed") && (
              <p className="ws-pdf-caption">{empty} 可以浏览原始页面。</p>
            )}
            {payload?.truncated && (
              <p className="ws-pdf-caption">
                文字快照覆盖部分原文，可以浏览完整 PDF。
              </p>
            )}
          </Suspense>
        ) : segments.length > 0 && payload?.status === "ready" ? (
          <article className="ws-paper" style={{ fontSize: (15 * zoom) / 100 }}>
            {isWord ? (
              <DocxReader
                segments={segments}
                search={needle}
                anchor={anchor}
                marks={marksBySegment}
              />
            ) : (
              <MarkdownReader
                segments={segments}
                search={needle}
                source={source}
                anchor={anchor}
                marks={marksBySegment}
              />
            )}
            {hasNextPage && (
              <button
                type="button"
                className="ws-subtle ws-more"
                onClick={() => void fetchNextPage()}
                disabled={isFetchingNextPage}
              >
                {isFetchingNextPage ? "正在加载…" : "继续加载正文"}
              </button>
            )}
            {error && (
              <p role="alert" className="ws-error">
                {errorText(error)}{" "}
                <button type="button" onClick={() => void query.refetch()}>
                  刷新
                </button>
              </p>
            )}
          </article>
        ) : (
          <div className="ws-reader-state" role={error ? "alert" : undefined}>
            {query.isLoading || payload?.status === "pending" ? (
              <LoaderCircle className="ws-spin" size={26} />
            ) : error || payload?.status === "failed" ? (
              <FileWarning size={27} />
            ) : (
              <BookOpen size={27} />
            )}
            <strong>{error ? errorText(error) : empty}</strong>
            {error && (
              <button
                type="button"
                className="ws-subtle"
                onClick={() => void query.refetch()}
              >
                重新加载
              </button>
            )}
          </div>
        )}
      </section>
      {notesOpen && (
        <NotesPanel
          id={id}
          noteSelecting={noteSelecting}
          toggleNoteSelection={toggleNoteSelection}
          focusedNote={
            savedNotes.error
              ? undefined
              : savedNotes.data?.find((entry) => entry.id === focusedNote)
          }
          onClose={closeNotes}
          locate={locate}
        />
      )}
      {note && (
        <NotePopover
          key={JSON.stringify(note.draft)}
          quote={note.draft.quote}
          pageOnly={note.pageOnly}
          position={{ left: note.left, top: note.top }}
          dismiss={clearNoteDraft}
          save={(content) => create.mutate({ draft: note.draft, content })}
          saving={create.isPending}
          error={create.error ? noteError(create.error) : undefined}
        />
      )}
    </div>
  )
}
