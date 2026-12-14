import { FileWarning, LoaderCircle } from "lucide-react"
import {
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentProxy,
} from "pdfjs-dist/legacy/build/pdf.mjs"
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url"
import {
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import "pdfjs-dist/web/pdf_viewer.css"
import type { Anchor } from "@/client"
import type { NoteMark } from "../anchors"
import { errorText, fileBytes } from "../api"
import { type PageSize, PdfPage, pdfScale } from "./PdfPage"

GlobalWorkerOptions.workerSrc = workerUrl

const PAGE_GAP = 16
const OVERSCAN = 280
type PageSlot = PageSize & { top: number }
type PageJump = { page: number }

function pageAt(slots: PageSlot[], offset: number) {
  let first = 0
  let last = slots.length - 1
  while (first < last) {
    const middle = Math.floor((first + last + 1) / 2)
    if (slots[middle].top <= offset) first = middle
    else last = middle - 1
  }
  return first
}

function readerOffset(frame: HTMLElement, scroller: HTMLElement) {
  return (
    scroller.getBoundingClientRect().top - frame.getBoundingClientRect().top
  )
}

export default function PdfReader({
  id,
  jump,
  zoom,
  search,
  anchor,
  marks,
  onPages,
  onPageChange,
  onMatches,
  onMissing,
}: {
  id: string
  jump: PageJump
  zoom: number
  search: string
  anchor?: Anchor
  marks: Map<string, NoteMark[]>
  onPages: (count: number) => void
  onPageChange: (page: number) => void
  onMatches: (pages: number[] | null) => void
  onMissing: () => void
}) {
  const [opened, setOpened] = useState<{
    pdf: PDFDocumentProxy
    defaultSize: PageSize
  }>()
  const pdf = opened?.pdf
  const [error, setError] = useState<string>()
  const [width, setWidth] = useState(0)
  const [sizes, setSizes] = useState(new Map<number, PageSize>())
  const [range, setRange] = useState({ first: 0, last: 0 })
  const frame = useRef<HTMLElement>(null)
  const lastJump = useRef<PageJump>(null)
  const previousSlots = useRef<PageSlot[]>([])
  const previousTop = useRef(0)
  const jumpPosition = useRef<{ page: number; scrollTop: number } | null>(null)
  const revealedAnchor = useRef<Anchor>(null)

  useEffect(() => {
    const controller = new AbortController()
    let open: ReturnType<typeof getDocument> | undefined
    fileBytes(id, controller.signal)
      .then(async (blob) => {
        const data = await blob.arrayBuffer()
        if (controller.signal.aborted) return
        open = getDocument({
          data,
          enableXfa: false,
          useSystemFonts: false,
          cMapUrl: "/pdfjs-assets/cmaps/",
          cMapPacked: true,
          standardFontDataUrl: "/pdfjs-assets/standard_fonts/",
          wasmUrl: "/pdfjs-assets/wasm/",
        })
        const document = await open.promise
        const first = await document.getPage(1)
        const unit = first.getViewport({ scale: 1 })
        if (!controller.signal.aborted) {
          setOpened({
            pdf: document,
            defaultSize: { width: unit.width, height: unit.height },
          })
          onPages(document.numPages)
        }
      })
      .catch((reason) => {
        if (controller.signal.aborted) return
        setError(errorText(reason))
        if (
          reason &&
          typeof reason === "object" &&
          "status" in reason &&
          reason.status === 404
        )
          onMissing()
      })
    return () => {
      controller.abort()
      void open?.destroy().catch(() => undefined)
    }
  }, [id, onPages, onMissing])

  const measure = useCallback((page: number, size: PageSize) => {
    setSizes((known) => {
      const current = known.get(page)
      if (current?.width === size.width && current.height === size.height)
        return known
      return new Map(known).set(page, size)
    })
  }, [])

  const layout = useMemo(() => {
    const slots: PageSlot[] = []
    let height = 0
    let maxWidth = width
    if (!opened || width === 0) return { slots, height, maxWidth }
    for (let page = 1; page <= opened.pdf.numPages; page++) {
      const unit = sizes.get(page) ?? opened.defaultSize
      const scale = pdfScale(unit.width, width, zoom)
      const slot = {
        top: height,
        width: unit.width * scale,
        height: unit.height * scale,
      }
      slots.push(slot)
      height += slot.height + PAGE_GAP
      maxWidth = Math.max(maxWidth, slot.width)
    }
    return { slots, height: height - PAGE_GAP, maxWidth }
  }, [opened, sizes, width, zoom])

  const updateWindow = useEffectEvent(
    (element: HTMLElement, scroller: HTMLElement) => {
      const { slots } = layout
      if (!slots.length) return
      const top = readerOffset(element, scroller)
      previousTop.current = top
      const first = pageAt(slots, top - OVERSCAN)
      const last = pageAt(slots, top + scroller.clientHeight + OVERSCAN)
      setRange((current) =>
        current.first === first && current.last === last
          ? current
          : { first, last },
      )

      const preferred = jumpPosition.current
      if (preferred && Math.abs(preferred.scrollTop - scroller.scrollTop) < 2) {
        onPageChange(preferred.page)
        return
      }
      jumpPosition.current = null
      const available = scroller.scrollHeight - scroller.clientHeight
      const atBottom = available > 1 && available - scroller.scrollTop < 2
      onPageChange(atBottom ? slots.length : pageAt(slots, top + 56) + 1)
    },
  )

  useLayoutEffect(() => {
    const element = frame.current
    const scroller = element?.closest<HTMLElement>(".ws-reader-scroll")
    if (!element || !scroller || !layout.slots.length) return
    const oldSlots = previousSlots.current
    previousSlots.current = layout.slots
    if (lastJump.current !== jump) {
      lastJump.current = jump
      const page = Math.min(layout.slots.length, Math.max(1, jump.page))
      scroller.scrollTop +=
        layout.slots[page - 1].top - readerOffset(element, scroller)
      jumpPosition.current = { page, scrollTop: scroller.scrollTop }
    } else if (oldSlots.length && scroller.scrollTop > 0) {
      // Preserve the reading point when zoom or a measured page changes the layout.
      const top = previousTop.current
      const index = pageAt(oldSlots, top)
      const old = oldSlots[index]
      const next = layout.slots[index]
      const offset = top - old.top
      const resized =
        offset > old.height
          ? next.height + offset - old.height
          : (offset * next.height) / old.height
      scroller.scrollTop += next.top + resized - readerOffset(element, scroller)
    }
    updateWindow(element, scroller)
  }, [jump, layout.slots])

  useEffect(() => {
    const element = frame.current
    const scroller = element?.closest<HTMLElement>(".ws-reader-scroll")
    if (!element || !scroller) return
    let pending = 0
    function schedule() {
      if (pending) return
      pending = window.requestAnimationFrame(() => {
        pending = 0
        updateWindow(element!, scroller!)
      })
    }
    const observer = new ResizeObserver(() => {
      setWidth(element.clientWidth)
      schedule()
    })
    observer.observe(scroller)
    scroller.addEventListener("scroll", schedule, { passive: true })
    setWidth(element.clientWidth)
    return () => {
      window.cancelAnimationFrame(pending)
      observer.disconnect()
      scroller.removeEventListener("scroll", schedule)
    }
  }, [])

  const reveal = useCallback(
    (target: Anchor, paper: HTMLElement, offset: number) => {
      if (revealedAnchor.current === target) return
      revealedAnchor.current = target
      const scroller = paper.closest<HTMLElement>(".ws-reader-scroll")
      if (!scroller) return
      const viewport = scroller.getBoundingClientRect()
      const bounds = paper.getBoundingClientRect()
      if (bounds.top < viewport.bottom && bounds.bottom > viewport.top)
        scroller.scrollTop += bounds.top + offset - viewport.top - 60
    },
    [],
  )

  useEffect(() => {
    if (!pdf || !search.trim()) {
      onMatches([])
      return
    }
    const document = pdf
    const needle = search.trim().toLocaleLowerCase()
    let cancelled = false
    onMatches(null)
    async function scan() {
      const hits: number[] = []
      for (
        let number = 1;
        number <= document.numPages && !cancelled;
        number++
      ) {
        const current = await document.getPage(number)
        const text = await current.getTextContent()
        if (
          text.items
            .map((item) => ("str" in item ? item.str : ""))
            .join(" ")
            .toLocaleLowerCase()
            .includes(needle)
        )
          hits.push(number)
      }
      if (!cancelled) onMatches(hits)
    }
    void scan().catch(() => {
      if (!cancelled) onMatches([])
    })
    return () => {
      cancelled = true
    }
  }, [onMatches, pdf, search])

  return (
    <section className="ws-pdf-frame" ref={frame} aria-label="PDF 阅读页">
      {error ? (
        <div className="ws-reader-state" role="alert">
          <FileWarning size={25} />
          <strong>无法打开 PDF</strong>
          <p>{error}</p>
        </div>
      ) : pdf && layout.slots.length > 0 ? (
        <div
          className="ws-pdf-stack"
          style={{ width: layout.maxWidth, height: layout.height }}
        >
          {layout.slots
            .slice(range.first, range.last + 1)
            .map((slot, index) => {
              const page = range.first + index + 1
              return (
                <div
                  key={page}
                  className="ws-pdf-sheet"
                  data-pdf-sheet={page}
                  style={slot}
                >
                  <PdfPage
                    pdf={pdf}
                    page={page}
                    width={width}
                    zoom={zoom}
                    anchor={
                      anchor?.resolution === "exact" &&
                      anchor.position?.page === page
                        ? anchor
                        : undefined
                    }
                    notes={marks.get("page-" + page)}
                    onMeasure={measure}
                    onReveal={reveal}
                  />
                </div>
              )
            })}
        </div>
      ) : (
        <div className="ws-pdf-loading">
          <LoaderCircle className="ws-spin" size={16} /> 正在加载 PDF…
        </div>
      )}
    </section>
  )
}
