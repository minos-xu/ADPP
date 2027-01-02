import { FileWarning, LoaderCircle } from "lucide-react"
import {
  type PDFDocumentProxy,
  TextLayer,
} from "pdfjs-dist/legacy/build/pdf.mjs"
import { useEffect, useLayoutEffect, useRef, useState } from "react"
import type { Anchor } from "@/client"
import type { NoteMark } from "../anchors"
import { errorText } from "../api"
import { uniquePdfRange } from "./pdfSelection"

export type PageSize = { width: number; height: number }

export function pdfScale(width: number, available: number, zoom: number) {
  return (Math.min(available / width, 1.55) * zoom) / 100
}

type Mark = {
  left: number
  top: number
  width: number
  height: number
  note?: NoteMark
  first?: boolean
  focused?: boolean
}

export function PdfPage({
  pdf,
  page,
  width,
  zoom,
  anchor,
  notes,
  onMeasure,
  onReveal,
}: {
  pdf: PDFDocumentProxy
  page: number
  width: number
  zoom: number
  anchor?: Anchor
  notes?: NoteMark[]
  onMeasure: (page: number, size: PageSize) => void
  onReveal: (anchor: Anchor, paper: HTMLElement, offset: number) => void
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const textLayer = useRef<HTMLDivElement>(null)
  const [rendered, setRendered] = useState<{ width: number; zoom: number }>()
  const [error, setError] = useState<string>()
  const [rectangles, setRectangles] = useState<Mark[]>([])
  const ready = rendered?.width === width && rendered.zoom === zoom && !error

  useEffect(() => {
    const canvasNode = canvas.current
    const textNode = textLayer.current
    if (!canvasNode || !textNode) return
    let cancelled = false
    let paint:
      | ReturnType<Awaited<ReturnType<PDFDocumentProxy["getPage"]>>["render"]>
      | undefined
    let layer: TextLayer | undefined
    setError(undefined)
    setRendered(undefined)
    textNode.replaceChildren()

    async function render(canvas: HTMLCanvasElement, text: HTMLDivElement) {
      const current = await pdf.getPage(page)
      if (cancelled) return
      const unit = current.getViewport({ scale: 1 })
      onMeasure(page, { width: unit.width, height: unit.height })
      const scale = pdfScale(unit.width, width, zoom)
      const viewport = current.getViewport({ scale })
      const ratio = Math.min(
        window.devicePixelRatio || 1,
        2,
        Math.sqrt(8_000_000 / (viewport.width * viewport.height)),
      )
      canvas.width = Math.max(1, Math.floor(viewport.width * ratio))
      canvas.height = Math.max(1, Math.floor(viewport.height * ratio))
      canvas.style.width = viewport.width + "px"
      canvas.style.height = viewport.height + "px"
      text.style.setProperty("--scale-factor", String(scale))
      text.style.setProperty(
        "--total-scale-factor",
        String(scale * (unit.userUnit || 1)),
      )
      paint = current.render({
        canvas,
        viewport,
        transform: [ratio, 0, 0, ratio, 0, 0],
      })
      layer = new TextLayer({
        textContentSource: current.streamTextContent(),
        container: text,
        viewport,
      })
      await Promise.all([paint.promise, layer.render()])
      if (!cancelled) setRendered({ width, zoom })
    }

    void render(canvasNode, textNode).catch((reason) => {
      if (!cancelled) setError(errorText(reason))
    })
    return () => {
      cancelled = true
      paint?.cancel()
      layer?.cancel()
      canvasNode.width = 0
      canvasNode.height = 0
    }
  }, [onMeasure, page, pdf, width, zoom])

  useLayoutEffect(() => {
    const layer = textLayer.current
    const paper = layer?.parentElement
    if (!ready || !layer || !paper) return
    const bounds = paper.getBoundingClientRect()
    const locate = (quote: string, savedNote = false) =>
      Array.from(uniquePdfRange(layer, quote, savedNote)?.getClientRects() || [])
        .filter((rect) => rect.width > 0 && rect.height > 0)
        .map((rect) => ({
          left: rect.left - bounds.left,
          top: rect.top - bounds.top,
          width: rect.width,
          height: rect.height,
        }))
    const focused = anchor ? locate(anchor.quote) : []
    const saved = (notes || []).flatMap((note) =>
      (note.anchor.resolution === "exact" || note.anchor.resolution === "segment_only")
        ? locate(note.anchor.quote, true).map((rect, index) => ({
            ...rect,
            note,
            first: index === 0,
          }))
        : [],
    )
    setRectangles([
      ...focused.map((rect) => ({ ...rect, focused: true })),
      ...saved,
    ])
    if (anchor && focused[0]) {
      const offset = focused[0].top
      // The reader positions the target page before revealing the quote within it.
      const request = window.requestAnimationFrame(() =>
        onReveal(anchor, paper, offset),
      )
      return () => window.cancelAnimationFrame(request)
    }
  }, [anchor, notes, onReveal, ready])

  const fallbackNotes =
    ready &&
    notes?.filter(
      (note) => !rectangles.some((rect) => rect.note?.id === note.id),
    )
  const missingHighlight =
    ready && anchor && !rectangles.some((rect) => rect.focused)

  return (
    <>
      <canvas ref={canvas} aria-label={"PDF 第 " + page + " 页"} />
      <div
        className="textLayer"
        ref={textLayer}
        data-pdf-page={ready ? page : undefined}
      />
      {!ready && (
        <div className="ws-pdf-loading" role={error ? "alert" : undefined}>
          {error ? (
            <>
              <FileWarning size={16} /> 无法渲染第 {page} 页
            </>
          ) : (
            <>
              <LoaderCircle className="ws-spin" size={16} /> 正在渲染 PDF…
            </>
          )}
        </div>
      )}
      {(missingHighlight || (fallbackNotes && fallbackNotes.length > 0)) && (
        <div className="ws-pdf-page-status">
          {missingHighlight && (
            <output>已定位到此页，页面文字无法唯一对齐。</output>
          )}
          {fallbackNotes &&
            fallbackNotes.map((note) => (
              <button
                type="button"
                key={note.id}
                className="ws-subtle ws-source-note"
                onClick={note.open}
              >
                查看本页笔记
              </button>
            ))}
        </div>
      )}
      {ready && rectangles.length > 0 && (
        <div className="ws-pdf-marks">
          {rectangles.map(({ note, first, focused, ...rect }, index) => {
            const highlight =
              focused ||
              (note?.highlighted && anchor?.quote !== note.anchor.quote)
            const marker = first ? note : undefined
            if (!highlight && !marker) return null
            return (
              <span
                key={String(index)}
                className={highlight ? "ws-pdf-highlight" : undefined}
                style={rect}
                aria-hidden={!marker}
              >
                {marker && (
                  <button
                    type="button"
                    className="ws-pdf-note-marker"
                    onClick={marker.open}
                    aria-label="查看原文笔记"
                    aria-expanded={marker.highlighted}
                  >
                    笔
                  </button>
                )}
              </span>
            )
          })}
        </div>
      )}
    </>
  )
}
