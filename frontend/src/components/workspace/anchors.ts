import type { Anchor, AnchorDraft, ReadingSegment } from "@/client"

export function anchorDraft(anchor: Anchor): AnchorDraft {
  const {
    text_revision,
    segment_id,
    start,
    end,
    quote,
    prefix,
    suffix,
    page_only,
  } = anchor
  return {
    text_revision,
    segment_id,
    start,
    end,
    quote,
    prefix,
    suffix,
    page_only,
  }
}

export type NoteMark = {
  id: string
  anchor: Anchor
  highlighted: boolean
  open: () => void
}

export const codePoints = (text: string) => Array.from(text)

export function selectedOffsets(range: Range, segment: ReadingSegment) {
  function offset(node: Node, end: number) {
    const parent = node instanceof Element ? node : node.parentElement
    const part = parent?.closest<HTMLElement>("[data-canonical]")
    if (!part || part.closest("[data-segment]")?.id !== segment.id) return null
    const column = Number(part.dataset.column)
    const cells = segment.cells || []
    const text = part.dataset.column == null ? segment.text : cells[column]
    if (text == null || part.textContent !== text) return null
    const prefix = window.document.createRange()
    prefix.selectNodeContents(part)
    prefix.setEnd(node, end)
    const base =
      part.dataset.column == null
        ? 0
        : cells
            .slice(0, column)
            .reduce((size, cell) => size + codePoints(cell).length + 1, 0)
    return base + codePoints(prefix.toString()).length
  }

  const start = offset(range.startContainer, range.startOffset)
  const end = offset(range.endContainer, range.endOffset)
  if (start == null || end == null || start >= end) return null
  return {
    start,
    end,
    quote: codePoints(segment.text).slice(start, end).join(""),
  }
}

export function anchorLabel(anchor: Anchor) {
  const position = anchor.position
  if (position?.page != null) return `第 ${position.page} 页`
  if (position?.paragraph != null) return `段落 ${position.paragraph}`
  if (position?.table != null) {
    const cell =
      position.column == null
        ? ""
        : position.end_column === position.column
          ? `，第 ${position.column} 列`
          : `，第 ${position.column}–${position.end_column} 列`
    return `表格 ${position.table}，第 ${position.row} 行${cell}`
  }
  if (position?.source_line != null)
    return position.source_line === position.source_end_line
      ? `源文第 ${position.source_line} 行`
      : `源文第 ${position.source_line}–${position.source_end_line} 行`
  return "原文位置待核对"
}
