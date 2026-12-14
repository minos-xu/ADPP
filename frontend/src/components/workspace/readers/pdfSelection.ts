export function uniquePdfRange(layer: HTMLElement, quote: string) {
  const tokens = quote.trim().split(/\s+/u)
  const pattern = tokens
    .map((token) => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("\\s+")
  if (!pattern) return null

  const pieces: { node: Text; start: number; end: number }[] = []
  const content: string[] = []
  let length = 0
  const walker = window.document.createTreeWalker(
    layer,
    NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
  )
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node instanceof Text) {
      pieces.push({ node, start: length, end: length + node.length })
      content.push(node.data)
      length += node.length
    } else if (node instanceof HTMLBRElement) {
      content.push("\n")
      length += 1
    }
  }
  const hits = content.join("").matchAll(new RegExp(`(?=(${pattern}))`, "gu"))
  const match = hits.next().value
  if (!match || !hits.next().done) return null
  const start = match.index
  const end = start + match[1].length
  const first = pieces.find((part) => part.start <= start && start < part.end)
  const last = pieces.find((part) => part.start < end && end <= part.end)
  if (!first || !last) return null
  const range = window.document.createRange()
  range.setStart(first.node, start - first.start)
  range.setEnd(last.node, end - last.start)
  return range
}
