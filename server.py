"""
Local & Wi-Fi mobile server for Vocabpil PWA.

Run:
    python server.py
Then open the printed Mobile Wi-Fi URL on your phone's browser and tap
"Add to Home Screen" / "Install App".
"""
import argparse
import datetime as dt
import json
import mimetypes
import socket
import threading
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import vocabpil

DOCS_DIR = Path(__file__).parent / "docs"
GENERATE_LOCK = threading.Lock()


def get_lan_ip():
    """Find the local Wi-Fi IP address so the user can open the app from their phone."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


class VocabpilHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DOCS_DIR), **kwargs)

    def guess_type(self, path):
        if str(path).endswith("manifest.json"):
            return "application/manifest+json"
        return super().guess_type(path)

    def end_headers(self):
        path = urlparse(self.path).path
        if path.startswith("/data/") or path.startswith("/api/") or path.endswith("sw.js"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def _send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/status":
            meta = vocabpil.sync_docs_data()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "mode": "local-server",
                    "gemini_configured": bool(vocabpil.GEMINI_API_KEY),
                    "ntfy_configured": bool(vocabpil.NTFY_TOPIC),
                    "telegram_configured": bool(vocabpil.TELEGRAM_TOKEN and vocabpil.CHAT_ID),
                    "meta": meta,
                },
            )
            return
        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/generate":
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return

        slot = str(body.get("slot", "morning")).strip()
        today = dt.datetime.now(vocabpil.TZ).date()

        if not vocabpil.GEMINI_API_KEY and slot in (*vocabpil.SLOTS, "sunday_story"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "GEMINI_API_KEY is missing in .env"},
            )
            return

        with GENERATE_LOCK:
            try:
                if slot in vocabpil.SLOTS:
                    result = vocabpil.run_words(slot, today)
                elif slot == "sunday_revision":
                    result = vocabpil.run_sunday_revision(today)
                elif slot == "sunday_story":
                    result = vocabpil.run_sunday_story(today)
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"Unknown slot: {slot}"})
                    return
                meta = vocabpil.update_meta(vocabpil.load_data(), latest_action=slot)
                self._send_json(HTTPStatus.OK, {"ok": True, "slot": slot, "meta": meta, "result": result})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})


def main():
    mimetypes.add_type("application/json", ".json")
    mimetypes.add_type("application/javascript", ".js")

    parser = argparse.ArgumentParser(description="Run Vocabpil Mobile App server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    vocabpil.sync_docs_data()
    server = ThreadingHTTPServer((args.host, args.port), VocabpilHandler)
    lan_ip = get_lan_ip()
    print("=" * 56)
    print("Vocabpil Mobile App Server is running!")
    print(f"  PC Browser    : http://localhost:{args.port}")
    print(f"  Phone (Wi-Fi) : http://{lan_ip}:{args.port}")
    print("Press Ctrl+C to stop.")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
