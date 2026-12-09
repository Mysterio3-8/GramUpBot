"""Локальная раздача assets/ с CORS — нужна для загрузки картинок в Telegram Web из JS.

Запуск: python tools/serve_assets.py [port]
"""
from __future__ import annotations

import http.server
import os
import socketserver
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "assets"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args) -> None:  # тише в консоли
        pass


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8877
    os.chdir(ROOT)
    with socketserver.ThreadingTCPServer(("127.0.0.1", port), Handler) as httpd:
        print(f"assets -> http://127.0.0.1:{port}/{list(p.name for p in ROOT.iterdir())}", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
