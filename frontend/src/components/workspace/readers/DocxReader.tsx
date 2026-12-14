import type { Anchor, ReadingSegment } from "@/client"
import { codePoints, type NoteMark } from "../anchors"
import { AnchoredText } from "./AnchoredText"

export function DocxBlock({
  segment,
  highlighted,
  anchor,
  notes,
}: {
  segment: ReadingSegment
  highlighted: boolean
  anchor?: Anchor
  notes?: NoteMark[]
}) {
  const attrs = {
    id: segment.id,
    "data-segment": segment.id,
    "data-canonical": "",
    className: highlighted || anchor ? "ws-found" : undefined,
  }
  const text = (
    <AnchoredText
      text={segment.text || "\u00a0"}
      anchor={anchor}
      notes={notes}
    />
  )
  if (segment.kind === "heading") {
    if (segment.level === 1) return <h1 {...attrs}>{text}</h1>
    if (segment.level === 2) return <h2 {...attrs}>{text}</h2>
    return <h3 {...attrs}>{text}</h3>
  }
  return <p {...attrs}>{text}</p>
}

export function DocxReader({
  segments,
  search,
  anchor,
  marks,
}: {
  segments: ReadingSegment[]
  search: string
  anchor?: Anchor
  marks?: Map<string, NoteMark[]>
}) {
  const highlights = (segment: ReadingSegment) =>
    !!search && segment.text.toLocaleLowerCase().includes(search)
  const groups: { key: string; blocks: ReadingSegment[] }[] = []
  for (const segment of segments) {
    const key =
      segment.kind === "table_row" ? "table-" + segment.table : segment.id
    const last = groups[groups.length - 1]
    if (last?.key === key) last.blocks.push(segment)
    else groups.push({ key, blocks: [segment] })
  }
  return (
    <>
      {groups.map(({ key, blocks }) =>
        blocks[0].kind === "table_row" ? (
          <div className="ws-table-wrap" key={key}>
            <table>
              <tbody>
                {blocks.map((segment) => (
                  <tr
                    key={segment.id}
                    id={segment.id}
                    data-segment={segment.id}
                    className={
                      highlights(segment) || anchor?.segment_id === segment.id
                        ? "ws-found"
                        : undefined
                    }
                  >
                    {segment.cells?.map((cell, column) => (
                      <td
                        key={String(column)}
                        data-canonical=""
                        data-column={column}
                      >
                        <AnchoredText
                          text={cell}
                          notes={marks?.get(segment.id)}
                          anchor={
                            anchor?.segment_id === segment.id
                              ? anchor
                              : undefined
                          }
                          offset={segment.cells
                            ?.slice(0, column)
                            .reduce(
                              (size, previous) =>
                                size + codePoints(previous).length + 1,
                              0,
                            )}
                        />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <DocxBlock
            key={key}
            segment={blocks[0]}
            highlighted={highlights(blocks[0])}
            anchor={anchor?.segment_id === key ? anchor : undefined}
            notes={marks?.get(key)}
          />
        ),
      )}
    </>
  )
}
