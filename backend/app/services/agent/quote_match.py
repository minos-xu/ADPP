"""Map typography-only matches back to exact, contiguous source spans."""
import re
import unicodedata

def project(text: str, join_wrap: bool = False):
    chars, offsets = [], []
    i = 0
    while i < len(text):
        if join_wrap and i >= 3 and text[i-3:i].isascii() and text[i-3:i].isalpha():
            wrap = re.match(r"[-\u00ad][ \t]*\r?\n[ \t]*(?=[a-z]{2})", text[i:])
            if wrap:
                i += wrap.end()
                continue
        start = i
        i += 1
        if text[start].isspace():
            while i < len(text) and text[i].isspace():
                i += 1
            part = " "
        else:
            while i < len(text) and unicodedata.combining(text[i]):
                i += 1
            part = unicodedata.normalize("NFC", text[start:i])
        chars.extend(part)
        offsets.extend([(start, i)] * len(part))
    return "".join(chars), offsets

def original_span(source: str, quote: str, pdf: bool = False) -> str | None:
    if not any(c.isalnum() for c in quote):
        return None
    if quote in source:
        return quote
    needle, _ = project(quote)
    for join in ([False, True] if pdf else [False]):
        hay, offsets = project(source, join)
        pos = hay.find(needle)
        if pos < 0:
            continue
        end = pos + len(needle)
        raw = source[offsets[pos][0]:offsets[end-1][1]]
        if join and len(needle) < 16:
            continue
        if project(raw, join)[0] == needle:
            return raw
    return None

