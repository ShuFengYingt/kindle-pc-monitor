from __future__ import annotations

import json
import subprocess
import threading
import time
import types
from pathlib import Path

import monitor_server_lighting as ui


STATUS_FILE = Path(r"C:\ProgramData\KindleMonitor\lighting-status.json")
TASKS = {
    "constant": "KindleMonitor-Light-Constant",
    "immersive": "KindleMonitor-Light-Immersive",
}
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def request_mode(self, mode: str) -> None:
    if mode not in TASKS:
        return
    now = time.monotonic()
    with self.lock:
        changed = mode != self.requested
        self.requested = mode
        if not changed and mode == self.effective:
            return
        if self.worker is not None and self.worker.is_alive():
            return
        last_attempt = getattr(self, "last_attempt", 0.0)
        if not changed and self.status == "切换失败" and now - last_attempt < 15:
            return
        self.last_attempt = now
        self.status = "切换中"
        self.error = ""
        self.worker = threading.Thread(target=self._run, daemon=True, name="igame-lighting-task")
        self.worker.start()


def read_fresh_status(target: str, started: float) -> dict[str, object] | None:
    try:
        data = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        timestamp = float(data.get("timestamp", 0.0))
        if timestamp + 0.05 < started or data.get("mode") != target or data.get("state") != "complete":
            return None
        return data
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def run_task(self) -> None:
    while True:
        with self.lock:
            target = self.requested
        started = time.time()
        try:
            completed = subprocess.run(
                ["schtasks.exe", "/Run", "/TN", TASKS[target]],
                capture_output=True,
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            if completed.returncode != 0:
                result = None
                detail = "task_start_failed"
            else:
                deadline = time.monotonic() + 12
                result = None
                while time.monotonic() < deadline:
                    result = read_fresh_status(target, started)
                    if result is not None:
                        break
                    time.sleep(0.25)
                detail = "task_timeout" if result is None else str(result.get("error") or "igame_error")
        except (OSError, subprocess.SubprocessError):
            result = None
            detail = "task_call_failed"

        ok = result is not None and result.get("ok") is True
        with self.lock:
            if ok:
                self.effective = target
                self.status = "已切换"
                self.error = ""
            else:
                self.status = "切换失败"
                self.error = detail
            if self.requested == target:
                self.worker = None
                break
            self.status = "切换中"
            self.last_attempt = time.monotonic()


ui.lighting.request = types.MethodType(request_mode, ui.lighting)
ui.lighting._run = types.MethodType(run_task, ui.lighting)


if __name__ == "__main__":
    ui.base.main()
