import Markdown from "react-markdown"
import remarkGfm from "remark-gfm"
import type { Anchor, ReadingSegment } from "@/client"
import type { NoteMark } from "../anchors"
import { AnchoredText } from "./AnchoredText"

export function MarkdownReader({
  segments,
  search,
  source,
  anchor,
  marks,
}: {
  segments: ReadingSegment[]
  search: string
  source: boolean
  anchor?: Anchor
  marks?: Map<string, NoteMark[]>
}) {
  return (
    <>
      {segments.map((segment) => (
        <section
          key={segment.id}
          id={segment.id}
          data-segment={segment.id}
          className={
            anchor?.segment_id === segment.id ||
            (search && segment.text.toLocaleLowerCase().includes(search))
              ? "ws-found"
              : undefined
          }
        >
          {source ? (
            <pre className="ws-markdown-source" data-canonical="">
              <AnchoredText
                text={segment.text}
                notes={marks?.get(segment.id)}
                anchor={anchor?.segment_id === segment.id ? anchor : undefined}
              />
            </pre>
          ) : (
            <>
              {marks?.get(segment.id)?.map((note) => (
                <button
                  key={note.id}
                  type="button"
                  className="ws-subtle ws-source-note"
                  onClick={note.open}
                >
                  查看此处笔记
                </button>
              ))}
              <div data-canonical="">
                <Markdown
                  skipHtml
                  remarkPlugins={[remarkGfm]}
                  urlTransform={() => ""}
                  components={{
                    a: ({ children }) => <span>{children}</span>,
                    img: ({ alt }) => (
                      <span className="ws-image-omitted">
                        [图片{alt ? " · " + alt : ""}]
                      </span>
                    ),
                    table: ({ children }) => (
                      <div className="ws-table-wrap">
                        <table>{children}</table>
                      </div>
                    ),
                  }}
                >
                  {segment.text}
                </Markdown>
              </div>
            </>
          )}
        </section>
      ))}
    </>
  )
}
