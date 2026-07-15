from __future__ import annotations

import monitor_server_refresh10 as refresh


ui = refresh.ui
base = refresh.base
FULL_INTERVALS = refresh.FULL_INTERVALS
OPTION_TITLE_FONT = base.load_font(36, True)
OPTION_SUBTITLE_FONT = base.FONTS["small"]


def draw_ink_centered(draw, box, text, font, fill=0):
    """Center the actual rendered glyph bounds, not the font ascender box."""
    x1, y1, x2, y2 = box
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    width = right - left
    height = bottom - top
    x = (x1 + x2 - width) / 2 - left
    y = (y1 + y2 - height) / 2 - top
    draw.text((round(x), round(y)), text, fill=fill, font=font)


def option_button(draw, box, title, subtitle, active):
    x1, y1, x2, y2 = box
    fill = 0 if active else 255
    ink = 255 if active else 0
    draw.rounded_rectangle(box, radius=14, fill=fill, outline=0, width=3)

    title_bbox = draw.textbbox((0, 0), title, font=OPTION_TITLE_FONT)
    subtitle_bbox = draw.textbbox((0, 0), subtitle, font=OPTION_SUBTITLE_FONT)
    title_height = title_bbox[3] - title_bbox[1]
    subtitle_height = subtitle_bbox[3] - subtitle_bbox[1]
    gap = 7
    group_height = title_height + gap + subtitle_height
    group_top = y1 + ((y2 - y1) - group_height) / 2

    title_box = (x1, round(group_top), x2, round(group_top + title_height))
    subtitle_top = group_top + title_height + gap
    subtitle_box = (x1, round(subtitle_top), x2, round(subtitle_top + subtitle_height))
    draw_ink_centered(draw, title_box, title, OPTION_TITLE_FONT, ink)
    draw_ink_centered(draw, subtitle_box, subtitle, OPTION_SUBTITLE_FONT, ink)


def render_settings(refresh_delay: int, full_every: int, brightness: int, auto_brightness: bool):
    image = base.Image.new("L", (base.WIDTH, base.HEIGHT), 255)
    draw = base.ImageDraw.Draw(image)
    draw.rectangle((0, 0, base.WIDTH, 68), fill=0)
    base.put(draw, (20, 34), "‹ 返回总览", "body", "lm", 255)
    draw.line((158, 11, 158, 57), fill=255, width=2)
    base.put(draw, (184, 34), "显示、刷新与扩展", "header", "lm", 255)
    base.put(draw, (1002, 34), "设置保存在 Kindle", "small", "rm", 255)

    base.put(draw, (35, 87), "全屏刷新间隔", "body")
    base.put(draw, (989, 87), "按真实时间计时，不受局刷速度影响", "small", "ra")
    full_boxes = ((35, 110, 320, 205), (370, 110, 655, 205), (705, 110, 990, 205))
    full_options = (
        (150, "2 分 30 秒", "较少残影"),
        (300, "5 分钟", "均衡"),
        (600, "10 分钟", "最少闪烁"),
    )
    for box, (value, title, subtitle) in zip(full_boxes, full_options):
        option_button(draw, box, title, subtitle, full_every == value)

    base.put(draw, (35, 229), "局部刷新速度", "body")
    base.put(draw, (989, 229), "仅影响 Kindle 取图", "small", "ra")
    delay_boxes = ((35, 252, 320, 347), (370, 252, 655, 347), (705, 252, 990, 347))
    for box, value, subtitle in zip(delay_boxes, (2, 3, 5), ("更即时", "均衡", "更省电")):
        option_button(draw, box, f"{value} 秒", subtitle, refresh_delay == value)

    brightness = min(max(brightness, 0), 24)
    base.put(draw, (35, 371), "Kindle 屏幕亮度", "body")
    toggle_box = (760, 354, 990, 395)
    toggle_fill = 0 if auto_brightness else 255
    toggle_ink = 255 if auto_brightness else 0
    draw.rounded_rectangle(toggle_box, radius=10, fill=toggle_fill, outline=0, width=3)
    draw_ink_centered(draw, toggle_box, f"自动亮度：{'开' if auto_brightness else '关'}", OPTION_SUBTITLE_FONT, toggle_ink)
    brightness_boxes = ((35, 403, 320, 498), (370, 403, 655, 498), (705, 403, 990, 498))
    for box, title, subtitle, active in (
        (brightness_boxes[0], "－", "降低 2 档", False),
        (brightness_boxes[1], f"{brightness} / 24", "轻触切换快捷档", True),
        (brightness_boxes[2], "＋", "提高 2 档", False),
    ):
        option_button(draw, box, title, subtitle, active)

    requested, effective, status, error = ui.lighting.snapshot()
    _, color, igame_brightness = ui.read_igame_preset() if ui.lighting_available() else ("unknown", None, None)
    base.put(draw, (35, 522), "外设灯光（可选）", "body")
    if ui.lighting_available():
        if color is not None and igame_brightness is not None:
            preset_text = f"七彩虹自在星球 · RGB {color[0]}/{color[1]}/{color[2]} · 亮度 {igame_brightness}"
        else:
            preset_text = "七彩虹自在星球预设暂不可读"
        status_text = f"{status} · {preset_text}"
        if error:
            status_text = f"{status} · {error}"
        base.put(draw, (989, 522), status_text, "small", "ra")
        option_button(draw, (35, 548, 492, 650), "常量", "跟随自在星球静态预设", requested == "constant")
        option_button(draw, (532, 548, 990, 650), "沉浸", "屏幕取色 · 全局同步", requested == "immersive")
    else:
        base.put(draw, (989, 522), "未启用厂商适配器", "small", "ra")
        option_button(draw, (35, 548, 492, 650), "未启用", "默认 · 无厂商依赖", True)
        option_button(draw, (532, 548, 990, 650), "可选适配器", "七彩虹 iGame / 自在星球", False)

    draw.rectangle((0, 680, base.WIDTH, base.HEIGHT), fill=0)
    draw.line((341, 691, 341, 747), fill=255, width=2)
    draw.line((682, 691, 682, 747), fill=255, width=2)
    draw_ink_centered(draw, (0, 680, 341, base.HEIGHT), "立即全刷", base.FONTS["body"], 255)
    draw_ink_centered(draw, (342, 680, 682, base.HEIGHT), "返回总览", base.FONTS["body"], 255)
    draw_ink_centered(draw, (683, 680, base.WIDTH, base.HEIGHT), "退出监控", base.FONTS["body"], 255)
    return image


def settings_snapshot(self, orientation, refresh_delay, full_every, brightness, auto_brightness):
    orientation = "R" if orientation == "R" else "L"
    refresh_delay = refresh_delay if refresh_delay in {2, 3, 5} else 2
    full_every = full_every if full_every in set(FULL_INTERVALS) else 600
    brightness = min(max(brightness, 0), 24)
    key = (orientation, refresh_delay, full_every, brightness, auto_brightness) + ui.lighting_signature()
    with self.lock:
        cached = self.settings_payloads.get(key)
    if cached is not None:
        return cached
    payload = self.encode(render_settings(refresh_delay, full_every, brightness, auto_brightness), orientation)
    with self.lock:
        self.settings_payloads = {key: payload}
    return payload


ui.render_settings = render_settings
base.render_settings = render_settings
base.RenderCache.settings_snapshot = settings_snapshot


if __name__ == "__main__":
    base.main()
