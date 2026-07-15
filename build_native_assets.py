"""Export pixel-stable Kindle templates and small subset fonts."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "kindle-extension" / "pcmonitor" / "assets"
FONTS = ASSETS / "fonts"
SOURCE_FONTS = ROOT / ".cache-fonts"


def load_dashboard():
    # Import only after the redistributable subset fonts exist. monitor_server
    # prefers those fonts, which keeps PNG templates and Kindle runtime text
    # visually consistent on every build machine.
    import monitor_server_fontfix as dashboard

    return dashboard


def dummy_metrics(base):
    return base.Metrics(
        timestamp=time.time(),
        uptime_seconds=0,
        cpu_temp_c=0,
        cpu_power_w=0,
        cpu_percent=0,
        cpu_ghz=0,
        gpu_power_w=0,
        gpu_percent=0,
        gpu_mhz=0,
        gpu_temp_c=0,
        gpu_memory_gb=0,
        memory_percent=0,
        memory_used_gb=0,
        memory_total_gb=0,
        disk_read_mbps=0,
        disk_write_mbps=0,
        net_down_mbps=0,
        net_up_mbps=0,
        gateway_latency_ms=-1,
        aida_age_seconds=0,
        gateway_ip="",
        local_ip="",
    )


def white(draw, box) -> None:
    draw.rectangle(box, fill=255)


def export_templates(dashboard) -> None:
    base = dashboard.base
    metrics = dummy_metrics(base)
    overview = base._build_overview_base(metrics)
    cpu = base._build_detail_base(metrics, base._render_cpu_detail_full)
    gpu = base._build_detail_base(metrics, base._render_gpu_detail_full)
    network = base._build_detail_base(metrics, base.render_network)

    # GPU memory footer is dynamic but is outside the common detail masks.
    white(base.ImageDraw.Draw(gpu), (640, 696, 990, 740))
    # Gateway and dynamic chart scale labels are rendered on the Kindle.
    network_draw = base.ImageDraw.Draw(network)
    white(network_draw, (22, 218, 246, 247))
    for x1, y1, x2, y2 in ((18, 270, 502, 738), (522, 270, 1006, 738)):
        white(network_draw, (x1 + 8, y1 + 75, x1 + 46, y1 + 111))
        white(network_draw, (x1 + 8, y2 - 65, x1 + 46, y2 - 25))

    settings = dashboard.render_settings(2, 600, 12, False)
    settings_draw = base.ImageDraw.Draw(settings)
    for box in (
        (33, 108, 322, 207), (368, 108, 657, 207), (703, 108, 992, 207),
        (33, 250, 322, 349), (368, 250, 657, 349), (703, 250, 992, 349),
        (33, 401, 322, 500), (368, 401, 657, 500), (703, 401, 992, 500),
        (33, 546, 494, 652), (530, 546, 992, 652),
        (758, 352, 992, 397),
    ):
        white(settings_draw, box)
    white(settings_draw, (270, 502, 1004, 544))

    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, image in {
        "overview": overview,
        "cpu": cpu,
        "gpu": gpu,
        "network": network,
        "settings": settings,
    }.items():
        image.save(ASSETS / f"{name}.png", format="PNG", compress_level=9)


def subset_font(source: Path, destination: Path, text: str) -> None:
    options = Options()
    options.layout_features = ["*"]
    options.name_IDs = [0, 1, 2, 3, 4, 5, 6]
    options.name_legacy = True
    options.name_languages = [0x409, 0x804]
    font = TTFont(source, fontNumber=0, recalcTimestamp=False)
    subsetter = Subsetter(options=options)
    subsetter.populate(text=text)
    subsetter.subset(font)
    font.save(destination)


def export_fonts(regular_source: Path, bold_source: Path) -> None:
    # Static Chinese labels are baked into the PNG templates. This set covers
    # every value/status string that can be composed locally at runtime.
    runtime_text = """
        0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz
        .,:;+-/%()[]<>·—–_ ℃：－＋
        年月日星期一二三四五六天小时分秒
        正常数据延迟未连接已连接等待自在星球已切换切换中切换失败
        自在星球预设暂不可读常量沉浸跟随静态屏幕取色全局同步
        自动亮度开关降低提高档轻触切换快捷均衡更即时更省电
        较少残影最少闪烁电脑离线正在重连高温内存告警
        RGB AIDA CPU GPU GHz MHz GB Mbps MB/s ms W
    """
    runtime_text = "".join(runtime_text.splitlines())

    # Keep the subset small while guaranteeing that every UI label baked into
    # a template (and every label rendered dynamically on the Kindle) exists.
    # Reading source text is deliberately more robust than maintaining a
    # second hand-written list whenever the Chinese copy changes.
    ui_sources = [
        ROOT / "monitor_server.py",
        ROOT / "monitor_server_fontfix.py",
        ROOT / "monitor_server_refresh10.py",
        ROOT / "monitor_server_lighting.py",
        ROOT / "monitor_server_native.py",
        ROOT / "clock-render" / "main.go",
        *sorted((ROOT / "native-monitor").glob("*.go")),
    ]
    for source in ui_sources:
        runtime_text += source.read_text(encoding="utf-8")

    FONTS.mkdir(parents=True, exist_ok=True)
    subset_font(regular_source, FONTS / "regular.ttf", runtime_text)
    subset_font(bold_source, FONTS / "bold.ttf", runtime_text)
    manifest = {
        "version": 2,
        "templates": ["overview", "cpu", "gpu", "network", "settings"],
        "logical_size": [1024, 758],
        "font": "Noto Sans CJK SC subsets (SIL Open Font License 1.1)",
    }
    (ASSETS / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    regular = Path(os.environ.get("KINDLE_MONITOR_FONT_REGULAR", SOURCE_FONTS / "NotoSansCJKsc-Regular.otf"))
    bold = Path(os.environ.get("KINDLE_MONITOR_FONT_BOLD", SOURCE_FONTS / "NotoSansCJKsc-Bold.otf"))
    if not regular.exists() or not bold.exists():
        raise SystemExit(
            "Missing redistributable source fonts. Set KINDLE_MONITOR_FONT_REGULAR/BOLD "
            "or download Noto Sans CJK SC into .cache-fonts."
        )
    export_fonts(regular, bold)
    dashboard = load_dashboard()
    export_templates(dashboard)
    print(ASSETS)
