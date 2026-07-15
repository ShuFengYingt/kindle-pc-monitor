"""Lightweight metrics API for the Kindle-native dashboard renderer.

The legacy /screen.png route is retained as an on-demand compatibility path,
but no image is pre-rendered in the background.
"""

from __future__ import annotations

import argparse
import io
import json
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import monitor_server_fontfix as dashboard


base = dashboard.base
ui = dashboard.ui
API_VERSION = 2


def state_payload(sampler: base.Sampler) -> bytes:
    metrics = sampler.snapshot()
    available = ui.lighting_available()
    requested, effective, status, error = ui.lighting.snapshot() if available else ("", "", "未启用", "")
    preset_mode, color, brightness = ui.read_igame_preset() if available else ("unknown", None, None)
    payload = {
        "version": API_VERSION,
        "server_time": time.time(),
        "metrics": asdict(metrics),
        "lighting": {
            "available": available,
            "provider": ui.LIGHTING_PROVIDER,
            "requested": requested,
            "effective": effective,
            "status": status,
            "error": error,
            "preset_mode": preset_mode,
            "color": list(color) if color is not None else None,
            "brightness": brightness,
        },
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class NativeHandler(BaseHTTPRequestHandler):
    sampler: base.Sampler

    def send_payload(self, payload: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/api/v1/state":
            mode = query.get("lighting_mode", [""])[0].lower()
            if ui.lighting_available() and mode in {"constant", "immersive"}:
                ui.lighting.request(mode)
            try:
                payload = state_payload(self.sampler)
            except RuntimeError:
                self.send_error(503, "Metrics are warming up")
                return
            self.send_payload(payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/health":
            try:
                payload = json.dumps(
                    asdict(self.sampler.snapshot()),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            except RuntimeError:
                self.send_error(503, "Metrics are warming up")
                return
            self.send_payload(payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/screen.png":
            # Compatibility only: native clients use /api/v1/state.
            orientation = query.get("orientation", ["L"])[0].upper()
            view = query.get("view", ["overview"])[0].lower()
            metrics = self.sampler.snapshot()
            if view == "settings":
                try:
                    refresh_delay = int(query.get("refresh_delay", ["2"])[0])
                    full_every = int(query.get("full_every", ["600"])[0])
                    brightness = int(query.get("brightness", ["12"])[0])
                    auto_brightness = query.get("auto_brightness", ["0"])[0] == "1"
                except ValueError:
                    refresh_delay, full_every, brightness, auto_brightness = 2, 600, 12, False
                image = dashboard.render_settings(
                    refresh_delay, full_every, brightness, auto_brightness
                )
            else:
                image = base.render(metrics, view, self.sampler.history_snapshot())
            output = io.BytesIO()
            image.rotate(-90 if orientation == "R" else 90, expand=True).save(
                output, format="PNG", compress_level=1
            )
            self.send_payload(output.getvalue(), "image/png")
            return

        payload = (
            b'<html><body><p>Kindle PC Monitor native API</p>'
            b'<p><a href="/health">health</a></p></body></html>'
        )
        self.send_payload(payload, "text/html; charset=utf-8")

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.client_address[0]} - {format % args}", flush=True)


def main() -> None:
    base.configure_headless_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    sampler = base.Sampler()
    sampler.sample()
    sampler.start()
    NativeHandler.sampler = sampler
    server = ThreadingHTTPServer((args.host, args.port), NativeHandler)
    print(
        f"Kindle native metrics API listening on http://{args.host}:{args.port}/api/v1/state",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
