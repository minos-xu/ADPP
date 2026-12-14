import { Fragment } from "react"
import type { Anchor } from "@/client"
import { codePoints, type NoteMark } from "../anchors"

export function AnchoredText({
  text,
  anchor,
  notes,
  offset = 0,
}: {
  text: string
  anchor?: Anchor
  notes?: NoteMark[]
  offset?: number
}) {
  if (!anchor && !notes?.length) return text
  const characters = codePoints(text)
  function interval(value: Anchor) {
    if (
      value.resolution !== "exact" ||
      value.start == null ||
      value.end == null
    )
      return undefined
    const start = Math.max(value.start - offset, 0)
    const end = Math.min(value.end - offset, characters.length)
    return start < end ? { start, end } : undefined
  }

  const focused = anchor && interval(anchor)
  const ranges = (notes || []).flatMap((note) => {
    const span = interval(note.anchor)
    return span ? [{ ...note, ...span }] : []
  })
  const cuts = new Set([0, characters.length])
  for (const { start, end } of ranges) {
    cuts.add(start)
    cuts.add(end)
  }
  if (focused) {
    cuts.add(focused.start)
    cuts.add(focused.end)
  }
  const positions = [...cuts].sort((a, b) => a - b)
  return positions.slice(0, -1).map((start, index) => {
    const end = positions[index + 1]
    const content = characters.slice(start, end).join("")
    const selected =
      (focused && focused.start <= start && focused.end >= end) ||
      ranges.some(
        (note) => note.highlighted && note.start <= start && note.end >= end,
      )
    const markers = ranges.filter(
      (note) => note.end === end && note.anchor.end === offset + end,
    )
    return (
      <Fragment key={start}>
        {selected ? <mark className="ws-anchor-mark">{content}</mark> : content}
        {markers.map((note) => (
          <span key={note.id} className="ws-text-note-marker">
            <button
              type="button"
              className="ws-note-mark"
              onClick={note.open}
              aria-label={"查看原文笔记：" + note.anchor.quote}
              aria-expanded={note.highlighted}
            />
          </span>
        ))}
      </Fragment>
    )
  })
}
