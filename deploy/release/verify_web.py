"""Check the Shanghai loopback site against its build or the active proxy's files."""
import argparse
import hashlib
import re
import subprocess
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ORIGIN = "http://127.0.0.1:8018/"
FOOTER = re.compile(rb'<footer id="adpp-icp".*?</footer>', re.DOTALL)
ASSET = re.compile(rb'(?:src|href)="(/assets/[\w.-]+\.(?:js|css))"')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_html(raw, page, footer_sha256):
    if footer_sha256:
        matches = FOOTER.findall(page)
        if len(matches) != 1 or digest(matches[0]) != footer_sha256:
            raise ValueError("The approved ICP footer is missing, duplicated or changed")
        # Nginx inserts this exact approved footer immediately before </body>.
        if raw.count(b"</body>") != 1 or page != raw.replace(
            b"</body>", matches[0] + b"</body>"
        ):
            raise ValueError("Unexpected HTML difference outside the footer")
    elif page != raw:
        raise ValueError("Unexpected HTML difference")
    assets = [a.decode() for a in ASSET.findall(raw)]
    if not all(any(p.endswith(ext) for p in assets) for ext in (".js", ".css")):
        raise ValueError("Missing entry JS or CSS")
    return assets


def main():
    args = argparse.ArgumentParser()
    src = args.add_mutually_exclusive_group(required=True)
    src.add_argument("--dist", type=Path)
    src.add_argument("--proxy-container")
    args.add_argument("--footer-sha256")
    options = args.parse_args()
    client = build_opener(ProxyHandler({}))

    def get(path):
        with client.open(ORIGIN + path.lstrip("/"), timeout=12) as res:
            if res.status != 200 or res.geturl() != ORIGIN + path.lstrip("/"):
                raise ValueError("Unexpected HTTP status or redirect")
            return res.read()

    def read(path):
        if options.dist:
            return (options.dist / path.lstrip("/")).read_bytes()
        return subprocess.check_output(
            ["docker", "exec", options.proxy_container, "cat", "/usr/share/nginx/html" + path],
            stdin=subprocess.DEVNULL,
        )

    raw = read("/index.html")
    assets = validate_html(raw, get("/"), options.footer_sha256)
    print("HTML verified", digest(raw))
    for name in assets:
        expected = read(name)
        if not expected or get(name) != expected:
            raise ValueError(f"Invalid entry asset {name}")
        print(name, digest(expected))


if __name__ == "__main__":
    main()
