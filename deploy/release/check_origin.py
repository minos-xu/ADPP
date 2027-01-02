import hashlib
import re
import sys
from pathlib import Path

def check_dist(directory):
    directory = Path(directory)
    page = (directory / "index.html").read_text(encoding="utf-8")
    entries = re.findall(r'<script\b[^>]*\bsrc="(/assets/[\w.-]+\.js)"',page)
    if len(entries) != 1:
        raise ValueError("Expected one JS entry")
    entry = directory / entries[0].lstrip("/")
    data = entry.read_bytes()
    js = data.decode()
    base = re.findall(r"""\.BASE\s*=\s*["']([^"']*)["']""",js)
    if base != [""] or "/api/v1/login/access-token" not in js:
        raise ValueError("Reject non-same-origin or missing login API in built entry")
    print("same-origin", entries[0], hashlib.sha256(data).hexdigest())

if __name__ == "__main__":
    check_dist(sys.argv[1])
