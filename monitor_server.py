"""AIDA64 hardware dashboard for a landscape Kindle Paperwhite 2."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import winreg
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import psutil
from PIL import Image, ImageDraw, ImageFont


WIDTH = 1024
HEIGHT = 758
AIDA_KEY = r"Software\FinalWire\AIDA64\SensorValues"
CPU_ALERT_TEMP = 85.0
GPU_ALERT_TEMP = 85.0
MEMORY_ALERT_PERCENT = 90.0


def configure_headless_logging() -> None:
    """Give pythonw.exe durable output streams without creating a console window."""
    root = Path(__file__).resolve().parent
    if sys.stdout is None:
        sys.stdout = (root / "monitor-server.log").open("a", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = (root / "monitor-server-error.log").open("a", encoding="utf-8", buffering=1)


@dataclass(frozen=True)
class Metrics:
    timestamp: float
    uptime_seconds: float
    cpu_temp_c: float
    cpu_power_w: float
    cpu_percent: float
    cpu_ghz: float
    gpu_power_w: float
    gpu_percent: float
    gpu_mhz: float
    gpu_temp_c: float
    gpu_memory_gb: float
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_read_mbps: float
    disk_write_mbps: float
    net_down_mbps: float
    net_up_mbps: float
    gateway_latency_ms: float
    aida_age_seconds: float
    gateway_ip: str
    local_ip: str


def number(value: str | int | float | None, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


class AidaReader:
    def read(self) -> dict[str, str]:
        values: dict[str, str] = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AIDA_KEY) as key:
                index = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    if name.startswith("Value."):
                        values[name[6:]] = str(value)
                    index += 1
        except FileNotFoundError:
            pass
        return values


class NetworkProbe:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.gateway, self.local_ip = self._find_gateway()
        self.latency_ms = -1.0

    @staticmethod
    def _find_gateway() -> tuple[str, str]:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            result = subprocess.run(
                ["route.exe", "print", "-4", "0.0.0.0"],
                capture_output=True,
                text=True,
                errors="replace",
                creationflags=creationflags,
                timeout=5,
            )
            for line in result.stdout.splitlines():
                fields = line.split()
                if len(fields) >= 4 and fields[0] == "0.0.0.0" and fields[1] == "0.0.0.0":
                    return fields[2], fields[3]
        except (OSError, subprocess.SubprocessError):
            pass
        return "", ""

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True, name="network-probe").start()

    def run(self) -> None:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        while True:
            latency = -1.0
            if self.gateway:
                try:
                    result = subprocess.run(
                        ["ping.exe", "-n", "1", "-w", "700", self.gateway],
                        capture_output=True,
                        text=True,
                        errors="replace",
                        creationflags=creationflags,
                        timeout=2,
                    )
                    match = re.search(r"[=<]\s*(\d+)\s*ms", result.stdout, re.IGNORECASE)
                    if result.returncode == 0 and match:
                        latency = float(match.group(1))
                except (OSError, subprocess.SubprocessError):
                    pass
            with self.lock:
                self.latency_ms = latency
            time.sleep(5.0)

    def snapshot(self) -> tuple[float, str, str]:
        with self.lock:
            return self.latency_ms, self.gateway, self.local_ip


class Sampler:
    def __init__(self) -> None:
        self.aida = AidaReader()
        self.network = NetworkProbe()
        self.lock = threading.Lock()
        self.metrics: Metrics | None = None
        self.history: deque[Metrics] = deque(maxlen=60)
        self.last_aida_heartbeat = ""
        self.last_aida_change = time.monotonic()
        self.last_aida_restart = 0.0
        self.aida_restart_lock = threading.Lock()
        counters = psutil.net_io_counters()
        self.last_net_received = counters.bytes_recv
        self.last_net_sent = counters.bytes_sent
        self.last_net_sample = time.monotonic()

    def start(self) -> None:
        self.network.start()
        threading.Thread(target=self.run, daemon=True, name="metrics").start()

    def run(self) -> None:
        while True:
            self.sample()
            time.sleep(1.0)

    def sample(self) -> Metrics:
        aida = self.aida.read()
        self._check_aida_heartbeat(aida.get("STIME", ""))
        memory = psutil.virtual_memory()
        now_monotonic = time.monotonic()
        counters = psutil.net_io_counters()
        elapsed = max(0.001, now_monotonic - self.last_net_sample)
        net_down_mbps = max(0.0, counters.bytes_recv - self.last_net_received) * 8 / elapsed / 1_000_000
        net_up_mbps = max(0.0, counters.bytes_sent - self.last_net_sent) * 8 / elapsed / 1_000_000
        self.last_net_received = counters.bytes_recv
        self.last_net_sent = counters.bytes_sent
        self.last_net_sample = now_monotonic
        gateway_latency, gateway_ip, local_ip = self.network.snapshot()
        aida_age = max(0.0, now_monotonic - self.last_aida_change)

        result = Metrics(
            timestamp=time.time(),
            uptime_seconds=max(0.0, time.time() - psutil.boot_time()),
            cpu_temp_c=number(aida.get("TCPUDIO"), number(aida.get("TCPU"))),
            cpu_power_w=number(aida.get("PCPUPKG"), number(aida.get("PCPU"))),
            cpu_percent=number(aida.get("SCPUUTI"), psutil.cpu_percent()),
            cpu_ghz=number(aida.get("SCPUCLK"), 0.0) / 1000.0,
            gpu_power_w=number(aida.get("PGPU1")),
            gpu_percent=number(aida.get("SGPU1UTI")),
            gpu_mhz=number(aida.get("SGPU1CLK")),
            gpu_temp_c=number(aida.get("TGPU1"), number(aida.get("TGPU1SOC"))),
            gpu_memory_gb=(number(aida.get("SGPU1USEDDEMEM")) + number(aida.get("SGPU1USEDDYMEM"))) / 1024.0,
            memory_percent=number(aida.get("SMEMUTI"), memory.percent),
            memory_used_gb=number(aida.get("SUSEDMEM"), memory.used / 1024**2) / 1024.0,
            memory_total_gb=memory.total / 1024**3,
            disk_read_mbps=number(aida.get("SDSK1READSPD")),
            disk_write_mbps=number(aida.get("SDSK1WRITESPD")),
            net_down_mbps=net_down_mbps,
            net_up_mbps=net_up_mbps,
            gateway_latency_ms=gateway_latency,
            aida_age_seconds=aida_age,
            gateway_ip=gateway_ip,
            local_ip=local_ip,
        )
        with self.lock:
            self.metrics = result
            self.history.append(result)
        return result

    def _check_aida_heartbeat(self, heartbeat: str) -> None:
        now = time.monotonic()
        if heartbeat and heartbeat != self.last_aida_heartbeat:
            self.last_aida_heartbeat = heartbeat
            self.last_aida_change = now
            return
        if (
            now - self.last_aida_change >= 15.0
            and now - self.last_aida_restart >= 60.0
            and self.aida_restart_lock.acquire(blocking=False)
        ):
            self.last_aida_restart = now
            threading.Thread(target=self._restart_aida, daemon=True, name="aida-watchdog").start()

    def _restart_aida(self) -> None:
        before = self.last_aida_heartbeat
        try:
            print("AIDA64 heartbeat stale; restarting sensor source", flush=True)
            processes = []
            for process in psutil.process_iter(("pid", "name")):
                if (process.info.get("name") or "").lower() == "aida64.exe":
                    try:
                        process.terminate()
                        processes.append(process)
                    except (psutil.AccessDenied, psutil.NoSuchProcess):
                        pass
            _, alive = psutil.wait_procs(processes, timeout=5.0)
            for process in alive:
                try:
                    process.kill()
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    pass

            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            task = subprocess.run(
                ["schtasks.exe", "/Run", "/TN", "KindleMonitor-AIDA64"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
                timeout=10,
            )
            if task.returncode != 0:
                print(f"AIDA64 startup task unavailable: {task.stderr.strip()}", flush=True)
                return
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                time.sleep(1.0)
                heartbeat = self.aida.read().get("STIME", "")
                if heartbeat and heartbeat != before:
                    self.last_aida_heartbeat = heartbeat
                    self.last_aida_change = time.monotonic()
                    with self.lock:
                        self.history.clear()
                    print("AIDA64 sensor output recovered", flush=True)
                    return
            print("AIDA64 restart did not restore registry heartbeat", flush=True)
        except Exception as exc:
            print(f"AIDA64 watchdog failed: {exc}", flush=True)
        finally:
            self.aida_restart_lock.release()

    def snapshot(self) -> Metrics:
        with self.lock:
            if self.metrics is None:
                raise RuntimeError("metrics are warming up")
            return self.metrics

    def history_snapshot(self) -> list[Metrics]:
        with self.lock:
            return list(self.history)


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    bundled = Path(__file__).resolve().parent / "kindle-extension" / "pcmonitor" / "assets" / "fonts"
    bundled_font = bundled / ("bold.ttf" if bold else "regular.ttf")
    if bundled_font.exists():
        return ImageFont.truetype(str(bundled_font), size)
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = ["msyhbd.ttc", "simhei.ttf", "arialbd.ttf"] if bold else ["msyh.ttc", "simsun.ttc", "arial.ttf"]
    for name in names:
        path = windows / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


FONTS = {
    "header": load_font(29, True),
    "panel": load_font(25, True),
    "mega": load_font(78, True),
    "huge": load_font(62, True),
    "large": load_font(44, True),
    "medium": load_font(30, True),
    "body": load_font(22),
    "small": load_font(18),
}


def put(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    value: str,
    font: str = "body",
    anchor: str | None = None,
    fill: int = 0,
) -> None:
    draw.text(xy, value, fill=fill, font=FONTS[font], anchor=anchor)


def card(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], title: str, index: str) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=14, outline=0, width=3)
    draw.rectangle((x1 + 3, y1 + 3, x2 - 3, y1 + 63), fill=0)
    put(draw, (x1 + 19, y1 + 18), title, "panel", fill=255)
    put(draw, (x2 - 82, y1 + 32), "点击查看", "small", "rm", 255)
    draw.rounded_rectangle((x2 - 66, y1 + 13, x2 - 17, y1 + 51), radius=9, outline=255, width=2)
    put(draw, (x2 - 41, y1 + 32), index, "small", "mm", 255)
    draw.rectangle((x1 + 16, y2 - 15, x1 + 24, y2 - 7), fill=0)
    draw.line((x1 + 31, y2 - 11, x2 - 16, y2 - 11), fill=0, width=2)


def segmented_bar(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], percent: float, segments: int = 12) -> None:
    x1, y1, x2, y2 = box
    gap = 5
    segment_width = (x2 - x1 - gap * (segments - 1)) / segments
    active = round(min(max(percent, 0.0), 100.0) / 100.0 * segments)
    for index in range(segments):
        sx1 = round(x1 + index * (segment_width + gap))
        sx2 = round(sx1 + segment_width)
        if index < active:
            draw.rounded_rectangle((sx1, y1, sx2, y2), radius=3, fill=0)
        else:
            draw.rounded_rectangle((sx1, y1, sx2, y2), radius=3, outline=0, width=2)


def uptime_text(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    return f"{days}天 {hours:02d}小时 {minutes:02d}分"


def _render_overview_full(metrics: Metrics) -> Image.Image:
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)

    # Status masthead: current time and host uptime share a single baseline grid.
    now = datetime.fromtimestamp(metrics.timestamp)
    weekdays = "一二三四五六日"
    draw.rectangle((0, 0, WIDTH, 74), fill=0)
    put(draw, (19, 36), now.strftime("%H:%M"), "large", "lm", 255)
    put(draw, (178, 25), now.strftime("%m月%d日"), "body", "lm", 255)
    put(draw, (178, 52), f"星期{weekdays[now.weekday()]}", "small", "lm", 255)
    draw.line((332, 14, 332, 60), fill=255, width=2)
    put(draw, (361, 37), "电脑运行时间", "body", "lm", 255)
    put(draw, (880, 37), uptime_text(metrics.uptime_seconds), "medium", "rm", 255)
    draw.line((906, 14, 906, 60), fill=255, width=2)
    put(draw, (962, 37), "设置", "body", "mm", 255)

    cpu_box = (18, 92, 498, 532)
    gpu_box = (526, 92, 1006, 532)
    card(draw, cpu_box, "处理器  CPU", "01")
    card(draw, gpu_box, "图形处理器  GPU", "02")

    # CPU hero values.
    put(draw, (39, 189), "核心温度", "small")
    put(draw, (39, 225), f"{metrics.cpu_temp_c:.0f}", "mega")
    put(draw, (181, 279), "℃", "medium")
    draw.line((253, 179, 253, 316), fill=0, width=3)
    put(draw, (278, 188), "封装功耗", "small")
    put(draw, (278, 224), f"{metrics.cpu_power_w:.0f}", "large")
    put(draw, (405, 246), "W", "body")
    put(draw, (278, 280), "频率", "small")
    put(draw, (472, 274), f"{metrics.cpu_ghz:.2f} GHz", "medium", "ra")
    draw.line((38, 337, 478, 337), fill=0, width=2)
    put(draw, (39, 361), "处理器负载", "body")
    put(draw, (473, 355), f"{metrics.cpu_percent:.0f}%", "medium", "ra")
    segmented_bar(draw, (39, 413, 473, 447), metrics.cpu_percent)
    put(draw, (39, 470), "处理器型号", "small")
    put(draw, (473, 470), "RYZEN 7 9700X", "small", "ra")

    # GPU hero values.
    put(draw, (547, 189), "实时功耗", "small")
    put(draw, (547, 225), f"{metrics.gpu_power_w:.0f}", "mega")
    put(draw, (683, 279), "W", "medium")
    draw.line((761, 179, 761, 316), fill=0, width=3)
    put(draw, (786, 188), "核心频率", "small")
    put(draw, (786, 224), f"{metrics.gpu_mhz:.0f}", "large")
    put(draw, (976, 246), "MHz", "body", "ra")
    put(draw, (786, 280), "图形核心", "small")
    put(draw, (976, 280), "RADEON", "body", "ra")
    draw.line((546, 337, 986, 337), fill=0, width=2)
    put(draw, (547, 361), "显卡负载", "body")
    put(draw, (981, 355), f"{metrics.gpu_percent:.0f}%", "medium", "ra")
    segmented_bar(draw, (547, 413, 981, 447), metrics.gpu_percent)
    put(draw, (547, 470), "显卡型号", "small")
    put(draw, (981, 470), "AMD RADEON GRAPHICS", "small", "ra")

    # Memory gets the useful lower strip; disk remains intentionally compact.
    memory_box = (18, 550, 705, 738)
    disk_box = (725, 550, 1006, 738)
    draw.rounded_rectangle(memory_box, radius=14, outline=0, width=3)
    draw.rectangle((18, 550, 174, 738), fill=0)
    put(draw, (96, 583), "内存", "panel", "mm", 255)
    put(draw, (96, 653), f"{metrics.memory_percent:.0f}%", "large", "mm", 255)
    put(draw, (198, 579), "系统内存占用", "body")
    put(draw, (679, 579), f"{metrics.memory_used_gb:.1f} / {metrics.memory_total_gb:.1f} GB", "body", "ra")
    segmented_bar(draw, (198, 631, 679, 669), metrics.memory_percent, 14)
    put(draw, (198, 694), "已用容量 / 总容量", "small")

    draw.rounded_rectangle(disk_box, radius=14, outline=0, width=3)
    draw.rectangle((728, 553, 1003, 601), fill=0)
    put(draw, (745, 564), "磁盘 I/O", "body", fill=255)
    put(draw, (980, 566), "网络 ›", "small", "ra", 255)
    draw.line((865, 617, 865, 690), fill=0, width=2)
    put(draw, (795, 628), "↓ 读取", "small", "mm")
    put(draw, (795, 673), f"{metrics.disk_read_mbps:.1f}", "medium", "mm")
    put(draw, (936, 628), "↑ 写入", "small", "mm")
    put(draw, (936, 673), f"{metrics.disk_write_mbps:.1f}", "medium", "mm")
    put(draw, (865, 716), "MB/s", "small", "mm")
    return image


def detail_header(draw: ImageDraw.ImageDraw, metrics: Metrics, title: str) -> None:
    now = datetime.fromtimestamp(metrics.timestamp)
    draw.rectangle((0, 0, WIDTH, 74), fill=0)
    put(draw, (20, 37), "‹ 返回总览", "body", "lm", 255)
    draw.line((158, 14, 158, 60), fill=255, width=2)
    put(draw, (184, 37), title, "header", "lm", 255)
    put(draw, (665, 37), now.strftime("%H:%M"), "large", "rm", 255)
    put(draw, (691, 37), "电脑已运行", "small", "lm", 255)
    put(draw, (1003, 37), uptime_text(metrics.uptime_seconds), "body", "rm", 255)


def metric_tile(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    label: str,
    value: str,
    unit: str,
) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=13, outline=0, width=3)
    draw.rectangle((x1 + 3, y1 + 3, x2 - 3, y1 + 45), fill=0)
    put(draw, ((x1 + x2) // 2, y1 + 24), label, "small", "mm", 255)
    put(draw, ((x1 + x2) // 2, y1 + 103), value, "large", "mm")
    put(draw, ((x1 + x2) // 2, y2 - 17), unit, "small", "mm")


def trend_chart(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    title: str,
    values: list[float],
    suffix: str,
    minimum: float,
    maximum: float,
) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=14, outline=0, width=3)
    draw.rectangle((x1 + 3, y1 + 3, x2 - 3, y1 + 55), fill=0)
    put(draw, (x1 + 18, y1 + 17), title, "body", fill=255)
    current = values[-1] if values else 0.0
    put(draw, (x2 - 18, y1 + 16), f"{current:.0f}{suffix}", "body", "ra", 255)

    px1, py1, px2, py2 = x1 + 48, y1 + 88, x2 - 24, y2 - 39
    for row in range(5):
        y = round(py1 + (py2 - py1) * row / 4)
        for start in range(px1, px2, 18):
            draw.line((start, y, min(start + 9, px2), y), fill=0, width=1)
    put(draw, (x1 + 16, py1), f"{maximum:.0f}", "small", "lm")
    put(draw, (x1 + 16, py2), f"{minimum:.0f}", "small", "lm")

    if len(values) >= 2:
        span = max(1.0, maximum - minimum)
        points = []
        for index, value in enumerate(values):
            x = round(px1 + (px2 - px1) * index / (len(values) - 1))
            normalized = min(max((value - minimum) / span, 0.0), 1.0)
            y = round(py2 - (py2 - py1) * normalized)
            points.append((x, y))
        draw.line(points, fill=0, width=4, joint="curve")
        x, y = points[-1]
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=255, outline=0, width=3)
    put(draw, ((px1 + px2) // 2, y2 - 18), "最近 60 秒", "small", "mm")


def _render_cpu_detail_full(metrics: Metrics, history: list[Metrics]) -> Image.Image:
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    detail_header(draw, metrics, "处理器详情  CPU")
    tiles = [(18, 92, 250, 250), (270, 92, 502, 250), (522, 92, 754, 250), (774, 92, 1006, 250)]
    metric_tile(draw, tiles[0], "核心温度", f"{metrics.cpu_temp_c:.0f}", "℃")
    metric_tile(draw, tiles[1], "封装功耗", f"{metrics.cpu_power_w:.0f}", "W")
    metric_tile(draw, tiles[2], "处理器负载", f"{metrics.cpu_percent:.0f}", "%")
    metric_tile(draw, tiles[3], "当前频率", f"{metrics.cpu_ghz:.2f}", "GHz")
    loads = [item.cpu_percent for item in history]
    temperatures = [item.cpu_temp_c for item in history]
    trend_chart(draw, (18, 270, 502, 738), "处理器负载趋势", loads, "%", 0, 100)
    trend_chart(draw, (522, 270, 1006, 738), "核心温度趋势", temperatures, "℃", 30, 100)
    return image


def _render_gpu_detail_full(metrics: Metrics, history: list[Metrics]) -> Image.Image:
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    detail_header(draw, metrics, "图形处理器详情  GPU")
    tiles = [(18, 92, 250, 250), (270, 92, 502, 250), (522, 92, 754, 250), (774, 92, 1006, 250)]
    metric_tile(draw, tiles[0], "实时功耗", f"{metrics.gpu_power_w:.0f}", "W")
    metric_tile(draw, tiles[1], "显卡负载", f"{metrics.gpu_percent:.0f}", "%")
    metric_tile(draw, tiles[2], "核心频率", f"{metrics.gpu_mhz:.0f}", "MHz")
    metric_tile(draw, tiles[3], "核心温度", f"{metrics.gpu_temp_c:.0f}", "℃")
    loads = [item.gpu_percent for item in history]
    powers = [item.gpu_power_w for item in history]
    power_max = max(100.0, max(powers, default=0.0) * 1.25)
    trend_chart(draw, (18, 270, 502, 738), "显卡负载趋势", loads, "%", 0, 100)
    trend_chart(draw, (522, 270, 1006, 738), "显卡功耗趋势", powers, "W", 0, power_max)
    return image


_OVERVIEW_BASE: Image.Image | None = None
_CPU_DETAIL_BASE: Image.Image | None = None
_GPU_DETAIL_BASE: Image.Image | None = None
DETAIL_TILES = [(18, 92, 250, 250), (270, 92, 502, 250), (522, 92, 754, 250), (774, 92, 1006, 250)]


def _build_overview_base(metrics: Metrics) -> Image.Image:
    image = _render_overview_full(metrics)
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 5, 315, 68), fill=0)
    draw.rectangle((700, 5, 892, 68), fill=0)
    for box in (
        (35, 215, 225, 318),
        (270, 215, 475, 273),
        (325, 271, 475, 316),
        (395, 345, 476, 400),
        (543, 215, 730, 318),
        (780, 215, 985, 273),
        (900, 345, 985, 400),
        (480, 568, 684, 612),
        (740, 650, 850, 701),
        (878, 650, 990, 701),
    ):
        draw.rectangle(box, fill=255)
    draw.rectangle((24, 610, 166, 691), fill=0)
    for box, segments in (
        ((35, 409, 477, 451), 12),
        ((543, 409, 985, 451), 12),
        ((194, 627, 683, 673), 14),
    ):
        draw.rectangle(box, fill=255)
        segmented_bar(draw, (box[0] + 4, box[1] + 4, box[2] - 4, box[3] - 4), 0, segments)
    return image


def _draw_overview_dynamic(draw: ImageDraw.ImageDraw, metrics: Metrics) -> None:
    now = datetime.fromtimestamp(metrics.timestamp)
    weekdays = "一二三四五六日"
    status = "AIDA 正常" if metrics.aida_age_seconds < 5 else f"数据延迟 {metrics.aida_age_seconds:.0f}s"
    put(draw, (620, 37), status, "small", "rm", 255)
    put(draw, (19, 36), now.strftime("%H:%M"), "large", "lm", 255)
    put(draw, (178, 25), now.strftime("%m月%d日"), "body", "lm", 255)
    put(draw, (178, 52), f"星期{weekdays[now.weekday()]}", "small", "lm", 255)
    put(draw, (880, 37), uptime_text(metrics.uptime_seconds), "medium", "rm", 255)

    put(draw, (39, 225), f"{metrics.cpu_temp_c:.0f}", "mega")
    put(draw, (181, 279), "℃", "medium")
    put(draw, (278, 224), f"{metrics.cpu_power_w:.0f}", "large")
    put(draw, (405, 246), "W", "body")
    put(draw, (472, 274), f"{metrics.cpu_ghz:.2f} GHz", "medium", "ra")
    put(draw, (473, 355), f"{metrics.cpu_percent:.0f}%", "medium", "ra")
    segmented_bar(draw, (39, 413, 473, 447), metrics.cpu_percent)
    if metrics.cpu_temp_c >= CPU_ALERT_TEMP:
        draw.rounded_rectangle((350, 105, 423, 142), radius=8, fill=255)
        put(draw, (386, 124), "高温", "small", "mm")

    put(draw, (547, 225), f"{metrics.gpu_power_w:.0f}", "mega")
    put(draw, (683, 279), "W", "medium")
    put(draw, (786, 224), f"{metrics.gpu_mhz:.0f}", "large")
    put(draw, (976, 246), "MHz", "body", "ra")
    put(draw, (981, 355), f"{metrics.gpu_percent:.0f}%", "medium", "ra")
    segmented_bar(draw, (547, 413, 981, 447), metrics.gpu_percent)
    if metrics.gpu_temp_c >= GPU_ALERT_TEMP:
        draw.rounded_rectangle((858, 105, 931, 142), radius=8, fill=255)
        put(draw, (894, 124), "高温", "small", "mm")

    put(draw, (96, 653), f"{metrics.memory_percent:.0f}%", "large", "mm", 255)
    if metrics.memory_percent >= MEMORY_ALERT_PERCENT:
        put(draw, (96, 714), "内存告警", "small", "mm", 255)
    put(draw, (679, 579), f"{metrics.memory_used_gb:.1f} / {metrics.memory_total_gb:.1f} GB", "body", "ra")
    segmented_bar(draw, (198, 631, 679, 669), metrics.memory_percent, 14)
    put(draw, (795, 673), f"{metrics.disk_read_mbps:.1f}", "medium", "mm")
    put(draw, (936, 673), f"{metrics.disk_write_mbps:.1f}", "medium", "mm")


def render_overview(metrics: Metrics) -> Image.Image:
    global _OVERVIEW_BASE
    if _OVERVIEW_BASE is None:
        _OVERVIEW_BASE = _build_overview_base(metrics)
    image = _OVERVIEW_BASE.copy()
    _draw_overview_dynamic(ImageDraw.Draw(image), metrics)
    return image


def _build_detail_base(metrics: Metrics, renderer: object) -> Image.Image:
    image = renderer(metrics, [metrics])
    draw = ImageDraw.Draw(image)
    draw.rectangle((530, 4, 678, 69), fill=0)
    draw.rectangle((820, 4, 1012, 69), fill=0)
    for x1, y1, x2, _ in DETAIL_TILES:
        draw.rectangle((x1 + 5, y1 + 49, x2 - 5, y1 + 130), fill=255)
    for x1, y1, x2, _ in ((18, 270, 502, 738), (522, 270, 1006, 738)):
        draw.rectangle((x2 - 150, y1 + 5, x2 - 5, y1 + 53), fill=0)
    return image


def _draw_detail_header_dynamic(draw: ImageDraw.ImageDraw, metrics: Metrics) -> None:
    put(draw, (665, 37), datetime.fromtimestamp(metrics.timestamp).strftime("%H:%M"), "large", "rm", 255)
    put(draw, (1003, 37), uptime_text(metrics.uptime_seconds), "body", "rm", 255)


def _draw_metric_value(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], value: str) -> None:
    x1, y1, x2, _ = box
    put(draw, ((x1 + x2) // 2, y1 + 103), value, "large", "mm")


def _draw_trend_dynamic(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    values: list[float],
    suffix: str,
    minimum: float,
    maximum: float,
) -> None:
    x1, y1, x2, y2 = box
    current = values[-1] if values else 0.0
    put(draw, (x2 - 18, y1 + 16), f"{current:.0f}{suffix}", "body", "ra", 255)
    if len(values) < 2:
        return
    px1, py1, px2, py2 = x1 + 48, y1 + 88, x2 - 24, y2 - 39
    span = max(1.0, maximum - minimum)
    points = []
    for index, value in enumerate(values):
        x = round(px1 + (px2 - px1) * index / (len(values) - 1))
        normalized = min(max((value - minimum) / span, 0.0), 1.0)
        y = round(py2 - (py2 - py1) * normalized)
        points.append((x, y))
    draw.line(points, fill=0, width=4, joint="curve")
    x, y = points[-1]
    draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=255, outline=0, width=3)


def render_cpu_detail(metrics: Metrics, history: list[Metrics]) -> Image.Image:
    global _CPU_DETAIL_BASE
    if _CPU_DETAIL_BASE is None:
        _CPU_DETAIL_BASE = _build_detail_base(metrics, _render_cpu_detail_full)
    image = _CPU_DETAIL_BASE.copy()
    draw = ImageDraw.Draw(image)
    _draw_detail_header_dynamic(draw, metrics)
    for box, value in zip(
        DETAIL_TILES,
        (f"{metrics.cpu_temp_c:.0f}", f"{metrics.cpu_power_w:.0f}", f"{metrics.cpu_percent:.0f}", f"{metrics.cpu_ghz:.2f}"),
    ):
        _draw_metric_value(draw, box, value)
    _draw_trend_dynamic(draw, (18, 270, 502, 738), [item.cpu_percent for item in history], "%", 0, 100)
    _draw_trend_dynamic(draw, (522, 270, 1006, 738), [item.cpu_temp_c for item in history], "℃", 30, 100)
    return image


def render_gpu_detail(metrics: Metrics, history: list[Metrics]) -> Image.Image:
    global _GPU_DETAIL_BASE
    if _GPU_DETAIL_BASE is None:
        _GPU_DETAIL_BASE = _build_detail_base(metrics, _render_gpu_detail_full)
    image = _GPU_DETAIL_BASE.copy()
    draw = ImageDraw.Draw(image)
    _draw_detail_header_dynamic(draw, metrics)
    for box, value in zip(
        DETAIL_TILES,
        (f"{metrics.gpu_power_w:.0f}", f"{metrics.gpu_percent:.0f}", f"{metrics.gpu_mhz:.0f}", f"{metrics.gpu_temp_c:.0f}"),
    ):
        _draw_metric_value(draw, box, value)
    _draw_trend_dynamic(draw, (18, 270, 502, 738), [item.gpu_percent for item in history], "%", 0, 100)
    _draw_trend_dynamic(draw, (522, 270, 1006, 738), [item.gpu_power_w for item in history], "W", 0, 100)
    draw.rectangle((650, 700, 980, 735), fill=255)
    put(draw, (815, 720), f"最近 60 秒 · 显存占用 {metrics.gpu_memory_gb:.1f} GB", "small", "mm")
    return image


def render_network(metrics: Metrics, history: list[Metrics]) -> Image.Image:
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    detail_header(draw, metrics, "网络与数据状态")
    tiles = [(18, 92, 250, 250), (270, 92, 502, 250), (522, 92, 754, 250), (774, 92, 1006, 250)]
    latency = "--" if metrics.gateway_latency_ms < 0 else f"{metrics.gateway_latency_ms:.0f}"
    metric_tile(draw, tiles[0], "网关延迟", latency, f"ms · {metrics.gateway_ip or '未连接'}")
    metric_tile(draw, tiles[1], "实时下载", f"{metrics.net_down_mbps:.1f}", "Mbps")
    metric_tile(draw, tiles[2], "实时上传", f"{metrics.net_up_mbps:.1f}", "Mbps")
    metric_tile(draw, tiles[3], "传感器延迟", f"{metrics.aida_age_seconds:.0f}", "秒 · AIDA64")
    down = [item.net_down_mbps for item in history]
    up = [item.net_up_mbps for item in history]
    down_max = max(10.0, max(down, default=0.0) * 1.25)
    up_max = max(10.0, max(up, default=0.0) * 1.25)
    trend_chart(draw, (18, 270, 502, 738), "下载速率趋势", down, "M", 0, down_max)
    trend_chart(draw, (522, 270, 1006, 738), "上传速率趋势", up, "M", 0, up_max)
    return image


def setting_option(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    title: str,
    subtitle: str,
    active: bool,
) -> None:
    x1, y1, x2, y2 = box
    fill = 0 if active else 255
    ink = 255 if active else 0
    draw.rounded_rectangle(box, radius=14, fill=fill, outline=0, width=3)
    put(draw, ((x1 + x2) // 2, y1 + 43), title, "large", "mm", ink)
    put(draw, ((x1 + x2) // 2, y2 - 24), subtitle, "small", "mm", ink)


def render_settings(refresh_delay: int, full_every: int, brightness: int, auto_brightness: bool) -> Image.Image:
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH, 74), fill=0)
    put(draw, (20, 37), "‹ 返回总览", "body", "lm", 255)
    draw.line((158, 14, 158, 60), fill=255, width=2)
    put(draw, (184, 37), "显示与刷新设置", "header", "lm", 255)
    put(draw, (1002, 37), "设置保存在 Kindle", "small", "rm", 255)

    put(draw, (35, 100), "全屏刷新间隔", "body")
    put(draw, (989, 100), "数值越大，闪烁越少", "small", "ra")
    full_boxes = ((35, 135, 320, 255), (370, 135, 655, 255), (705, 135, 990, 255))
    for box, value in zip(full_boxes, (15, 30, 60)):
        seconds = value * refresh_delay
        duration = f"约 {seconds // 60}分{seconds % 60:02d}秒" if seconds >= 60 else f"约 {seconds}秒"
        setting_option(draw, box, f"每 {value} 次", duration, full_every == value)

    put(draw, (35, 298), "局部刷新速度", "body")
    put(draw, (989, 298), "仅影响 Kindle 取图，不增加采集频率", "small", "ra")
    delay_boxes = ((35, 333, 320, 453), (370, 333, 655, 453), (705, 333, 990, 453))
    for box, value, subtitle in zip(delay_boxes, (2, 3, 5), ("更即时", "均衡", "更省电")):
        setting_option(draw, box, f"{value} 秒", subtitle, refresh_delay == value)

    brightness = min(max(brightness, 0), 24)
    put(draw, (35, 496), "屏幕亮度", "body")
    put(draw, (168, 506), "手动调节会关闭自动", "small", "lm")
    toggle_box = (760, 478, 990, 523)
    toggle_fill = 0 if auto_brightness else 255
    toggle_ink = 255 if auto_brightness else 0
    draw.rounded_rectangle(toggle_box, radius=10, fill=toggle_fill, outline=0, width=3)
    put(draw, (875, 501), f"自动亮度：{'开' if auto_brightness else '关'}", "small", "mm", toggle_ink)
    brightness_boxes = ((35, 531, 320, 646), (370, 531, 655, 646), (705, 531, 990, 646))
    for box, title, subtitle, active in (
        (brightness_boxes[0], "－", "降低 2 档", False),
        (brightness_boxes[1], f"{brightness} / 24", "轻触切换快捷档位", True),
        (brightness_boxes[2], "＋", "提高 2 档", False),
    ):
        setting_option(draw, box, title, subtitle, active)

    draw.rectangle((0, 680, WIDTH, HEIGHT), fill=0)
    draw.line((341, 691, 341, 747), fill=255, width=2)
    draw.line((682, 691, 682, 747), fill=255, width=2)
    put(draw, (170, 719), "立即全刷", "body", "mm", 255)
    put(draw, (512, 719), "返回总览", "body", "mm", 255)
    put(draw, (853, 719), "退出监控", "body", "mm", 255)
    return image


def render(metrics: Metrics, view: str = "overview", history: list[Metrics] | None = None) -> Image.Image:
    history = history or [metrics]
    if view == "cpu":
        return render_cpu_detail(metrics, history)
    if view == "gpu":
        return render_gpu_detail(metrics, history)
    if view == "network":
        return render_network(metrics, history)
    return render_overview(metrics)


def enter_background_mode() -> None:
    """Make rendering yield CPU, I/O and memory priority to interactive work."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    thread_mode_background_begin = 0x00010000
    thread_priority_lowest = -2
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentThread.restype = wintypes.HANDLE
    kernel32.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
    kernel32.SetThreadPriority.restype = wintypes.BOOL
    thread = kernel32.GetCurrentThread()
    kernel32.SetThreadPriority(thread, thread_mode_background_begin)
    kernel32.SetThreadPriority(thread, thread_priority_lowest)


class RenderCache:
    """Pre-render PNGs off the request path at Windows background priority."""

    def __init__(self, sampler: Sampler, interval: float = 2.0) -> None:
        self.sampler = sampler
        self.interval = interval
        self.lock = threading.Lock()
        self.payloads: dict[tuple[str, str], bytes] = {}
        self.settings_payloads: dict[tuple[str, int, int, int, bool], bytes] = {}
        self.active_key = ("L", "overview")
        self.updated_at = 0.0

    @staticmethod
    def encode(dashboard: Image.Image, orientation: str) -> bytes:
        output = io.BytesIO()
        rotated = dashboard.rotate(-90 if orientation == "R" else 90, expand=True)
        rotated.save(output, format="PNG", compress_level=1)
        return output.getvalue()

    def prime(self) -> None:
        metrics = self.sampler.snapshot()
        history = self.sampler.history_snapshot()
        payloads: dict[tuple[str, str], bytes] = {}
        for view in ("overview", "cpu", "gpu", "network"):
            dashboard = render(metrics, view, history)
            for orientation in ("L", "R"):
                payloads[(orientation, view)] = self.encode(dashboard, orientation)
        with self.lock:
            self.payloads = payloads
            self.updated_at = time.time()

    def start(self) -> None:
        self.prime()
        threading.Thread(target=self.run, daemon=True, name="renderer").start()

    def run(self) -> None:
        enter_background_mode()
        while True:
            started = time.monotonic()
            with self.lock:
                orientation, view = self.active_key
            dashboard = render(self.sampler.snapshot(), view, self.sampler.history_snapshot())
            payload = self.encode(dashboard, orientation)
            with self.lock:
                self.payloads[(orientation, view)] = payload
                self.updated_at = time.time()
            time.sleep(max(0.05, self.interval - (time.monotonic() - started)))

    def snapshot(self, orientation: str, view: str) -> bytes:
        orientation = "R" if orientation == "R" else "L"
        view = view if view in {"overview", "cpu", "gpu", "network"} else "overview"
        with self.lock:
            self.active_key = (orientation, view)
            return self.payloads[(orientation, view)]

    def settings_snapshot(
        self,
        orientation: str,
        refresh_delay: int,
        full_every: int,
        brightness: int,
        auto_brightness: bool,
    ) -> bytes:
        orientation = "R" if orientation == "R" else "L"
        refresh_delay = refresh_delay if refresh_delay in {2, 3, 5} else 2
        full_every = full_every if full_every in {15, 30, 60} else 30
        brightness = min(max(brightness, 0), 24)
        key = (orientation, refresh_delay, full_every, brightness, auto_brightness)
        with self.lock:
            cached = self.settings_payloads.get(key)
        if cached is not None:
            return cached
        payload = self.encode(render_settings(refresh_delay, full_every, brightness, auto_brightness), orientation)
        with self.lock:
            self.settings_payloads[key] = payload
        return payload


class MonitorHandler(BaseHTTPRequestHandler):
    sampler: Sampler
    cache: RenderCache

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/screen.png":
            query = parse_qs(parsed.query)
            orientation = query.get("orientation", ["L"])[0].upper()
            view = query.get("view", ["overview"])[0].lower()
            if view == "settings":
                try:
                    refresh_delay = int(query.get("refresh_delay", ["2"])[0])
                    full_every = int(query.get("full_every", ["30"])[0])
                    brightness = int(query.get("brightness", ["12"])[0])
                    auto_brightness = query.get("auto_brightness", ["0"])[0] == "1"
                except ValueError:
                    refresh_delay, full_every, brightness, auto_brightness = 2, 30, 12, False
                payload = self.cache.settings_snapshot(
                    orientation,
                    refresh_delay,
                    full_every,
                    brightness,
                    auto_brightness,
                )
            else:
                payload = self.cache.snapshot(orientation, view)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(payload)
            return

        if route == "/health":
            try:
                metrics = self.sampler.snapshot()
            except RuntimeError:
                self.send_error(503, "Metrics are warming up")
                return
            payload = json.dumps(asdict(metrics), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        payload = b'<html><body><img src="/screen.png" width="1024"></body></html>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.client_address[0]} - {format % args}", flush=True)


def main() -> None:
    configure_headless_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--render-once", type=Path)
    parser.add_argument("--view", choices=("overview", "cpu", "gpu", "network"), default="overview")
    args = parser.parse_args()

    sampler = Sampler()
    sampler.sample()
    if args.render_once:
        render(sampler.snapshot(), args.view, sampler.history_snapshot()).save(args.render_once)
        print(args.render_once.resolve())
        return

    sampler.start()
    cache = RenderCache(sampler)
    cache.start()
    MonitorHandler.sampler = sampler
    MonitorHandler.cache = cache
    server = ThreadingHTTPServer((args.host, args.port), MonitorHandler)
    print(f"Kindle monitor listening on http://{args.host}:{args.port}/screen.png", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
