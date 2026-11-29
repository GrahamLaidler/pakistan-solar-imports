"""Serve the rendered site locally for previewing, telling the browser not to cache
files, so a page reload always shows the latest render.

Usage (from the project folder, after `quarto render`):
    uv run python scripts/serve.py          # http://127.0.0.1:8765
"""
import functools
import http.server
import sys
from pathlib import Path

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
SITE = Path(__file__).resolve().parents[1] / "_site"


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


if __name__ == "__main__":
    handler = functools.partial(NoCacheHandler, directory=str(SITE))
    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler) as httpd:
        print(f"Serving {SITE} at http://127.0.0.1:{PORT}", flush=True)
        httpd.serve_forever()
