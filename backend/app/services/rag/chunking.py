"""Split extracted text with source offsets and overlapping boundaries."""

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class TextChunk:
    content: str
    start: int
    end: int


def split_text(text: str, size: int, overlap: int) -> Iterator[TextChunk]:
    if size < 2 or not 0 <= overlap < size // 2:
        raise ValueError("Overlap must be below half the chunk size.")

    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            floor = start + size // 2
            for separators in (
                ("\n\n",),
                ("\n", "。", "！", "？", ". ", "! ", "? "),
                (" ",),
            ):
                boundary = max(
                    (
                        index + len(separator)
                        if (index := text.rfind(separator, floor, end)) >= 0
                        else -1
                    )
                    for separator in separators
                )
                if boundary > start:
                    end = boundary
                    break
        piece = text[start:end]
        trimmed = piece.strip()
        if trimmed:
            actual_start = start + len(piece) - len(piece.lstrip())
            yield TextChunk(trimmed, actual_start, actual_start + len(trimmed))
        if end == len(text):
            break
        start = end - overlap
