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

export function selectedOffsets(
  range: Range,
  segments: ReadingSegment[],
  first: ReadingSegment,
  last: ReadingSegment,
) {
  function offset(node: Node, end: number, segment: ReadingSegment) {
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

  const start = offset(range.startContainer, range.startOffset, first)
  const tail = offset(range.endContainer, range.endOffset, last)
  if (start == null || tail == null) return null
  const end = last.start - first.start + tail
  if (start >= end) return null
  if (end - start > 2000) return { start, end, quote: "" }
  const blocks = segments.slice(segments.indexOf(first), segments.indexOf(last) + 1)
  let text = ""
  let cursor = first.start
  for (const block of blocks) {
    const gap = block.start - cursor
    const separator = block === first || block.kind === "markdown" ? 0 : 2
    if (gap !== separator) return null
    text += "\n".repeat(gap) + block.text
    cursor = block.end
  }
  return { start, end, quote: codePoints(text).slice(start, end).join("") }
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

// A drag can end at offset zero in the following paragraph or on its wrapper.
// Restrict both ends to selected text, skipping controls and layout whitespace.
export function trimReadingRange(range: Range, root: HTMLElement) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (!range.intersectsNode(node)) return NodeFilter.FILTER_SKIP
      if (!node.parentElement?.closest("[data-canonical]"))
        return NodeFilter.FILTER_SKIP
      const start = node === range.startContainer ? range.startOffset : 0
      const end = node === range.endContainer ? range.endOffset : undefined
      return node.textContent?.slice(start, end).trim()
        ? NodeFilter.FILTER_ACCEPT
        : NodeFilter.FILTER_SKIP
    },
  })
  const first = walker.nextNode()
  if (!first) return false
  walker.currentNode = root
  const last = walker.lastChild()
  if (!last) return false
  if (first !== range.startContainer) range.setStart(first, 0)
  if (last !== range.endContainer) range.setEnd(last, last.textContent!.length)
  return true
}
