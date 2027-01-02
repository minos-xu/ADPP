export function uniquePdfRange(layer: HTMLElement, quote: string, allowPdfSpacing = false) {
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
  let start: number
  let end: number
  if (match) {
    if (!hits.next().done) return null
    start = match.index
    end = start + match[1].length
  } else {
    // PDF.js can split words across spans and insert layout-only line breaks.
    // Only recover long, unique selections on this same rendered page.
    if (!allowPdfSpacing) return null
    const target = quote.replace(/\s/gu, "")
    if (target.length < 12) return null
    const raw = content.join("")
    const indices: number[] = []
    for (let i = 0; i < raw.length; i++) {
      if (!/\s/u.test(raw.charAt(i))) indices.push(i)
    }
    const compact = raw.replace(/\s/gu, "")
    const offset = compact.indexOf(target)
    if (offset < 0 || compact.lastIndexOf(target) !== offset) return null
    start = indices[offset]
    end = indices[offset + target.length - 1] + 1
  }
  const first = pieces.find((part) => part.start <= start && start < part.end)
  const last = pieces.find((part) => part.start < end && end <= part.end)
  if (!first || !last) return null
  const range = window.document.createRange()
  range.setStart(first.node, start - first.start)
  range.setEnd(last.node, end - last.start)
  return range
}
