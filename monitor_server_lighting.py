from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import monitor_server as base


ROOT = Path(__file__).resolve().parent
BRIDGE = Path(r"C:\Program Files\KindleMonitor\igame-lighting-bridge.exe")
IGAME_CONFIG = Path(r"C:\Program Files\iGameCenter\CCData\Configs\GlobalLightingConfig.json")
LOCAL_CONFIG = ROOT / "config.local.json"


def configured_lighting_provider() -> str:
    """Return the explicitly enabled optional adapter, or ``none``.

    ``lighting_enabled`` is accepted for upgrades from the original release.
    New installations write the named provider so additional adapters can be
    added without changing the core monitor protocol.
    """
    override = os.environ.get("KINDLE_MONITOR_LIGHTING_PROVIDER", "").strip().lower()
    if override in {"none", "colorful_igame"}:
        return override
    try:
        config = json.loads(LOCAL_CONFIG.read_text(encoding="utf-8-sig"))
        provider = str(config.get("lighting_provider", "")).strip().lower()
        if provider:
            return provider
        if config.get("lighting_enabled") is True:
            return "colorful_igame"
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return "none"


LIGHTING_PROVIDER = configured_lighting_provider()


def lighting_available() -> bool:
    return LIGHTING_PROVIDER == "colorful_igame"


def read_igame_preset() -> tuple[str, tuple[int, int, int] | None, int | None]:
    try:
        data = json.loads(IGAME_CONFIG.read_text(encoding="utf-8"))
        effect = int(data.get("SelectEffect", -1))
        mode = "constant" if effect == 1 else "immersive" if effect == 9 else "unknown"
        static = data.get("EffectColors", {}).get("Static", {})
        color = tuple(max(0, min(255, int(static[key]))) for key in ("R", "G", "B"))
        brightness = max(0, min(255, int(data.get("Bri", 0))))
        return mode, color, brightness
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return "unknown", None, None


class LightingController:
    def __init__(self) -> None:
        detected, _, _ = read_igame_preset() if lighting_available() else ("unknown", None, None)
        self.lock = threading.Lock()
        self.requested = detected if detected in {"constant", "immersive"} else "constant"
        self.effective = detected if lighting_available() else ""
        self.status = "已连接" if detected != "unknown" else "等待七彩虹自在星球" if lighting_available() else "未启用"
        self.error = ""
        self.worker: threading.Thread | None = None

    def request(self, mode: str) -> None:
        if mode not in {"constant", "immersive"}:
            return
        with self.lock:
            changed = mode != self.requested
            self.requested = mode
            if not changed and mode == self.effective:
                return
            if self.worker is not None and self.worker.is_alive():
                return
            self.status = "切换中"
            self.error = ""
            self.worker = threading.Thread(target=self._run, daemon=True, name="igame-lighting")
            self.worker.start()

    def _run(self) -> None:
        while True:
            with self.lock:
                target = self.requested
            try:
                completed = subprocess.run(
                    [str(BRIDGE), target],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                line = completed.stdout.strip().splitlines()[-1] if completed.stdout.strip() else "{}"
                result = json.loads(line)
                ok = completed.returncode == 0 and result.get("ok") is True
                detail = "" if ok else str(result.get("error") or f"result_{result.get('result', completed.returncode)}")
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError, IndexError) as exc:
                ok, detail = False, type(exc).__name__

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

    def snapshot(self) -> tuple[str, str, str, str]:
        with self.lock:
            return self.requested, self.effective, self.status, self.error


lighting = LightingController()


def lighting_signature() -> tuple[object, ...]:
    requested, effective, status, error = lighting.snapshot()
    _, color, brightness = read_igame_preset() if lighting_available() else ("unknown", None, None)
    return LIGHTING_PROVIDER, requested, effective, status, error, color, brightness


def render_settings(
    refresh_delay: int,
    full_every: int,
    brightness: int,
    auto_brightness: bool,
):
    image = base.Image.new("L", (base.WIDTH, base.HEIGHT), 255)
    draw = base.ImageDraw.Draw(image)
    draw.rectangle((0, 0, base.WIDTH, 68), fill=0)
    base.put(draw, (20, 34), "‹ 返回总览", "body", "lm", 255)
    draw.line((158, 11, 158, 57), fill=255, width=2)
    base.put(draw, (184, 34), "显示、刷新与扩展", "header", "lm", 255)
    base.put(draw, (1002, 34), "设置保存在 Kindle", "small", "rm", 255)

    base.put(draw, (35, 87), "全屏刷新间隔", "body")
    base.put(draw, (989, 87), "数值越大，闪烁越少", "small", "ra")
    full_boxes = ((35, 110, 320, 205), (370, 110, 655, 205), (705, 110, 990, 205))
    for box, value in zip(full_boxes, (15, 30, 60)):
        seconds = value * refresh_delay
        duration = f"约 {seconds // 60}分{seconds % 60:02d}秒" if seconds >= 60 else f"约 {seconds}秒"
        base.setting_option(draw, box, f"每 {value} 次", duration, full_every == value)

    base.put(draw, (35, 229), "局部刷新速度", "body")
    base.put(draw, (989, 229), "仅影响 Kindle 取图", "small", "ra")
    delay_boxes = ((35, 252, 320, 347), (370, 252, 655, 347), (705, 252, 990, 347))
    for box, value, subtitle in zip(delay_boxes, (2, 3, 5), ("更即时", "均衡", "更省电")):
        base.setting_option(draw, box, f"{value} 秒", subtitle, refresh_delay == value)

    brightness = min(max(brightness, 0), 24)
    base.put(draw, (35, 371), "Kindle 屏幕亮度", "body")
    toggle_box = (760, 354, 990, 395)
    toggle_fill = 0 if auto_brightness else 255
    toggle_ink = 255 if auto_brightness else 0
    draw.rounded_rectangle(toggle_box, radius=10, fill=toggle_fill, outline=0, width=3)
    base.put(draw, (875, 375), f"自动亮度：{'开' if auto_brightness else '关'}", "small", "mm", toggle_ink)
    brightness_boxes = ((35, 403, 320, 498), (370, 403, 655, 498), (705, 403, 990, 498))
    for box, title, subtitle, active in (
        (brightness_boxes[0], "－", "降低 2 档", False),
        (brightness_boxes[1], f"{brightness} / 24", "轻触切换快捷档", True),
        (brightness_boxes[2], "＋", "提高 2 档", False),
    ):
        base.setting_option(draw, box, title, subtitle, active)

    requested, effective, status, error = lighting.snapshot()
    _, color, igame_brightness = read_igame_preset() if lighting_available() else ("unknown", None, None)
    base.put(draw, (35, 522), "外设灯光（可选）", "body")
    if lighting_available():
        if color is not None and igame_brightness is not None:
            preset_text = f"七彩虹自在星球 · RGB {color[0]}/{color[1]}/{color[2]} · 亮度 {igame_brightness}"
        else:
            preset_text = "七彩虹自在星球预设暂不可读"
        status_text = f"{status} · {preset_text}"
        if error:
            status_text = f"{status} · {error}"
        base.put(draw, (989, 522), status_text, "small", "ra")
        base.setting_option(draw, (35, 548, 492, 650), "常量", "跟随自在星球静态预设", requested == "constant")
        base.setting_option(draw, (532, 548, 990, 650), "沉浸", "屏幕取色 · 全局同步", requested == "immersive")
    else:
        base.put(draw, (989, 522), "未启用厂商适配器", "small", "ra")
        base.setting_option(draw, (35, 548, 492, 650), "未启用", "默认 · 无厂商依赖", True)
        base.setting_option(draw, (532, 548, 990, 650), "可选适配器", "七彩虹 iGame / 自在星球", False)

    draw.rectangle((0, 680, base.WIDTH, base.HEIGHT), fill=0)
    draw.line((341, 691, 341, 747), fill=255, width=2)
    draw.line((682, 691, 682, 747), fill=255, width=2)
    base.put(draw, (170, 719), "立即全刷", "body", "mm", 255)
    base.put(draw, (512, 719), "返回总览", "body", "mm", 255)
    base.put(draw, (853, 719), "退出监控", "body", "mm", 255)
    return image


def settings_snapshot(self, orientation, refresh_delay, full_every, brightness, auto_brightness):
    orientation = "R" if orientation == "R" else "L"
    refresh_delay = refresh_delay if refresh_delay in {2, 3, 5} else 2
    full_every = full_every if full_every in {15, 30, 60} else 30
    brightness = min(max(brightness, 0), 24)
    key = (orientation, refresh_delay, full_every, brightness, auto_brightness) + lighting_signature()
    with self.lock:
        cached = self.settings_payloads.get(key)
    if cached is not None:
        return cached
    payload = self.encode(render_settings(refresh_delay, full_every, brightness, auto_brightness), orientation)
    with self.lock:
        self.settings_payloads = {key: payload}
    return payload


original_do_get = base.MonitorHandler.do_GET


def do_get(self):
    parsed = urlparse(self.path)
    if parsed.path == "/screen.png":
        query = parse_qs(parsed.query)
        mode = query.get("lighting_mode", [""])[0].lower()
        if lighting_available() and mode in {"constant", "immersive"}:
            lighting.request(mode)
    original_do_get(self)


base.render_settings = render_settings
base.RenderCache.settings_snapshot = settings_snapshot
base.MonitorHandler.do_GET = do_get


if __name__ == "__main__":
    base.main()
