package main

import (
	"fmt"
	"image"
	"image/color"
	"image/draw"
	"image/png"
	"math"
	"os"
	"path/filepath"
	"strings"
	"time"

	"golang.org/x/image/font"
	"golang.org/x/image/font/opentype"
	"golang.org/x/image/math/fixed"
)

const (
	logicalWidth  = 1024
	logicalHeight = 758
)

type Metrics struct {
	Timestamp        float64 `json:"timestamp"`
	UptimeSeconds    float64 `json:"uptime_seconds"`
	CPUTempC         float64 `json:"cpu_temp_c"`
	CPUPowerW        float64 `json:"cpu_power_w"`
	CPUPercent       float64 `json:"cpu_percent"`
	CPUGHz           float64 `json:"cpu_ghz"`
	GPUPowerW        float64 `json:"gpu_power_w"`
	GPUPercent       float64 `json:"gpu_percent"`
	GPUMHz           float64 `json:"gpu_mhz"`
	GPUTempC         float64 `json:"gpu_temp_c"`
	GPUMemoryGB      float64 `json:"gpu_memory_gb"`
	MemoryPercent    float64 `json:"memory_percent"`
	MemoryUsedGB     float64 `json:"memory_used_gb"`
	MemoryTotalGB    float64 `json:"memory_total_gb"`
	DiskReadMBps     float64 `json:"disk_read_mbps"`
	DiskWriteMBps    float64 `json:"disk_write_mbps"`
	NetDownMbps      float64 `json:"net_down_mbps"`
	NetUpMbps        float64 `json:"net_up_mbps"`
	GatewayLatencyMS float64 `json:"gateway_latency_ms"`
	AIDAAgeSeconds   float64 `json:"aida_age_seconds"`
	GatewayIP        string  `json:"gateway_ip"`
	LocalIP          string  `json:"local_ip"`
}

type LightingState struct {
	Available  bool   `json:"available"`
	Provider   string `json:"provider"`
	Requested  string `json:"requested"`
	Effective  string `json:"effective"`
	Status     string `json:"status"`
	Error      string `json:"error"`
	PresetMode string `json:"preset_mode"`
	Color      []int  `json:"color"`
	Brightness *int   `json:"brightness"`
}

type APIState struct {
	Version    int           `json:"version"`
	ServerTime float64       `json:"server_time"`
	Metrics    Metrics       `json:"metrics"`
	Lighting   LightingState `json:"lighting"`
}

type Settings struct {
	RefreshDelay   int
	FullEvery      int
	Brightness     int
	AutoBrightness bool
	LightingMode   string
}

type HistorySample struct {
	At      float64
	Metrics Metrics
}

type textStyle struct {
	face font.Face
}

type Renderer struct {
	templates map[string]*image.Gray
	styles    map[string]textStyle
}

func loadGray(path string) (*image.Gray, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	source, err := png.Decode(file)
	if err != nil {
		return nil, err
	}
	destination := image.NewGray(source.Bounds())
	draw.Draw(destination, destination.Bounds(), source, source.Bounds().Min, draw.Src)
	return destination, nil
}

func loadOpenType(path string) (*opentype.Font, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	return opentype.Parse(data)
}

func newFace(parsed *opentype.Font, size float64) (font.Face, error) {
	return opentype.NewFace(parsed, &opentype.FaceOptions{
		Size:    size,
		DPI:     72,
		Hinting: font.HintingFull,
	})
}

func NewRenderer(assetRoot string) (*Renderer, error) {
	r := &Renderer{templates: map[string]*image.Gray{}, styles: map[string]textStyle{}}
	for _, name := range []string{"overview", "cpu", "gpu", "network", "settings"} {
		img, err := loadGray(filepath.Join(assetRoot, name+".png"))
		if err != nil {
			return nil, fmt.Errorf("load template %s: %w", name, err)
		}
		r.templates[name] = img
	}
	regular, err := loadOpenType(filepath.Join(assetRoot, "fonts", "regular.ttf"))
	if err != nil {
		return nil, err
	}
	bold, err := loadOpenType(filepath.Join(assetRoot, "fonts", "bold.ttf"))
	if err != nil {
		return nil, err
	}
	definitions := []struct {
		name string
		font *opentype.Font
		size float64
	}{
		{"header", bold, 29}, {"panel", bold, 25}, {"mega", bold, 78},
		{"huge", bold, 62}, {"large", bold, 44}, {"medium", bold, 30},
		{"body", regular, 22}, {"small", regular, 18}, {"option", bold, 36},
	}
	for _, definition := range definitions {
		face, err := newFace(definition.font, definition.size)
		if err != nil {
			return nil, err
		}
		r.styles[definition.name] = textStyle{face: face}
	}
	return r, nil
}

func cloneGray(source *image.Gray) *image.Gray {
	destination := image.NewGray(source.Bounds())
	copy(destination.Pix, source.Pix)
	return destination
}

func grayUniform(shade uint8) image.Image {
	return image.NewUniform(color.Gray{Y: shade})
}

func (r *Renderer) text(img *image.Gray, x, y int, value, style, anchor string, shade uint8) {
	face := r.styles[style].face
	bounds, _ := font.BoundString(face, value)
	minX, minY := bounds.Min.X.Ceil(), bounds.Min.Y.Ceil()
	maxX, maxY := bounds.Max.X.Ceil(), bounds.Max.Y.Ceil()
	baseX, baseY := x, y
	switch anchor {
	case "mm":
		baseX = x - (minX+maxX)/2
		baseY = y - (minY+maxY)/2
	case "lm":
		baseX = x - minX
		baseY = y - (minY+maxY)/2
	case "rm":
		baseX = x - maxX
		baseY = y - (minY+maxY)/2
	case "ra":
		baseX = x - maxX
		baseY = y - minY
	case "la":
		baseX = x - minX
		baseY = y - minY
	default:
		baseX = x - minX
		baseY = y - minY
	}
	drawer := &font.Drawer{
		Dst:  img,
		Src:  grayUniform(shade),
		Face: face,
		Dot:  fixed.P(baseX, baseY),
	}
	drawer.DrawString(value)
}

func fillRect(img *image.Gray, rectangle image.Rectangle, shade uint8) {
	rectangle = rectangle.Intersect(img.Bounds())
	for y := rectangle.Min.Y; y < rectangle.Max.Y; y++ {
		row := img.Pix[(y-img.Rect.Min.Y)*img.Stride:]
		for x := rectangle.Min.X; x < rectangle.Max.X; x++ {
			row[x-img.Rect.Min.X] = shade
		}
	}
}

func insideRounded(x, y int, rect image.Rectangle, radius int) bool {
	if x >= rect.Min.X+radius && x < rect.Max.X-radius {
		return true
	}
	if y >= rect.Min.Y+radius && y < rect.Max.Y-radius {
		return true
	}
	cx := rect.Min.X + radius
	if x >= rect.Max.X-radius {
		cx = rect.Max.X - radius - 1
	}
	cy := rect.Min.Y + radius
	if y >= rect.Max.Y-radius {
		cy = rect.Max.Y - radius - 1
	}
	dx, dy := x-cx, y-cy
	return dx*dx+dy*dy <= radius*radius
}

func fillRoundedRect(img *image.Gray, rect image.Rectangle, radius int, shade uint8) {
	rect = rect.Intersect(img.Bounds())
	for y := rect.Min.Y; y < rect.Max.Y; y++ {
		for x := rect.Min.X; x < rect.Max.X; x++ {
			if insideRounded(x, y, rect, radius) {
				img.SetGray(x, y, color.Gray{Y: shade})
			}
		}
	}
}

func outlineRoundedRect(img *image.Gray, rect image.Rectangle, radius, width int, shade uint8) {
	fillRoundedRect(img, rect, radius, shade)
	inner := image.Rect(rect.Min.X+width, rect.Min.Y+width, rect.Max.X-width, rect.Max.Y-width)
	fillRoundedRect(img, inner, maxInt(1, radius-width), 255)
}

func line(img *image.Gray, x0, y0, x1, y1, width int, shade uint8) {
	dx := absInt(x1 - x0)
	sx := -1
	if x0 < x1 {
		sx = 1
	}
	dy := -absInt(y1 - y0)
	sy := -1
	if y0 < y1 {
		sy = 1
	}
	err := dx + dy
	radius := maxInt(0, width/2)
	for {
		fillRect(img, image.Rect(x0-radius, y0-radius, x0+radius+1, y0+radius+1), shade)
		if x0 == x1 && y0 == y1 {
			break
		}
		e2 := 2 * err
		if e2 >= dy {
			err += dy
			x0 += sx
		}
		if e2 <= dx {
			err += dx
			y0 += sy
		}
	}
}

func circle(img *image.Gray, cx, cy, radius int, shade uint8) {
	for y := cy - radius; y <= cy+radius; y++ {
		for x := cx - radius; x <= cx+radius; x++ {
			if (x-cx)*(x-cx)+(y-cy)*(y-cy) <= radius*radius && image.Pt(x, y).In(img.Bounds()) {
				img.SetGray(x, y, color.Gray{Y: shade})
			}
		}
	}
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

func absInt(value int) int {
	if value < 0 {
		return -value
	}
	return value
}

func clamp(value, minimum, maximum float64) float64 {
	return math.Min(math.Max(value, minimum), maximum)
}

func uptimeText(seconds float64) string {
	minutes := int(seconds / 60)
	days := minutes / (24 * 60)
	minutes %= 24 * 60
	hours := minutes / 60
	minutes %= 60
	return fmt.Sprintf("%d天 %02d小时 %02d分", days, hours, minutes)
}

func segmentedBar(img *image.Gray, rect image.Rectangle, percent float64, segments int) {
	gap := 5
	segmentWidth := float64(rect.Dx()-gap*(segments-1)) / float64(segments)
	active := int(math.Round(clamp(percent, 0, 100) / 100 * float64(segments)))
	for index := 0; index < segments; index++ {
		x1 := int(math.Round(float64(rect.Min.X) + float64(index)*(segmentWidth+float64(gap))))
		x2 := int(math.Round(float64(x1) + segmentWidth))
		box := image.Rect(x1, rect.Min.Y, x2+1, rect.Max.Y+1)
		if index < active {
			fillRoundedRect(img, box, 3, 0)
		} else {
			outlineRoundedRect(img, box, 3, 2, 0)
		}
	}
}

func (r *Renderer) optionButton(img *image.Gray, rect image.Rectangle, title, subtitle string, active bool) {
	ink, background := uint8(0), uint8(255)
	if active {
		ink, background = 255, 0
	}
	fillRoundedRect(img, rect, 14, background)
	if !active {
		outlineRoundedRect(img, rect, 14, 3, 0)
	}
	titleFace := r.styles["option"].face
	subtitleFace := r.styles["small"].face
	titleBounds, _ := font.BoundString(titleFace, title)
	subtitleBounds, _ := font.BoundString(subtitleFace, subtitle)
	titleHeight := titleBounds.Max.Y.Ceil() - titleBounds.Min.Y.Ceil()
	subtitleHeight := subtitleBounds.Max.Y.Ceil() - subtitleBounds.Min.Y.Ceil()
	groupHeight := titleHeight + 7 + subtitleHeight
	groupTop := rect.Min.Y + (rect.Dy()-groupHeight)/2
	r.text(img, (rect.Min.X+rect.Max.X)/2, groupTop+titleHeight/2, title, "option", "mm", ink)
	r.text(img, (rect.Min.X+rect.Max.X)/2, groupTop+titleHeight+7+subtitleHeight/2, subtitle, "small", "mm", ink)
}

func historyValues(history []HistorySample, selector func(Metrics) float64) []float64 {
	values := make([]float64, 0, len(history))
	for _, sample := range history {
		values = append(values, selector(sample.Metrics))
	}
	return values
}

func maxValue(values []float64, fallback float64) float64 {
	result := fallback
	for _, value := range values {
		if value > result {
			result = value
		}
	}
	return result
}

func (r *Renderer) trend(img *image.Gray, rect image.Rectangle, values []float64, suffix string, minimum, maximum float64, drawScale bool) {
	current := 0.0
	if len(values) > 0 {
		current = values[len(values)-1]
	}
	r.text(img, rect.Max.X-18, rect.Min.Y+16, fmt.Sprintf("%.0f%s", current, suffix), "body", "ra", 255)
	px1, py1 := rect.Min.X+48, rect.Min.Y+88
	px2, py2 := rect.Max.X-24, rect.Max.Y-39
	if drawScale {
		r.text(img, rect.Min.X+16, py1, fmt.Sprintf("%.0f", maximum), "small", "lm", 0)
		r.text(img, rect.Min.X+16, py2, fmt.Sprintf("%.0f", minimum), "small", "lm", 0)
	}
	if len(values) < 2 {
		return
	}
	span := math.Max(1, maximum-minimum)
	previousX, previousY := 0, 0
	for index, value := range values {
		x := int(math.Round(float64(px1) + float64(px2-px1)*float64(index)/float64(len(values)-1)))
		normalized := clamp((value-minimum)/span, 0, 1)
		y := int(math.Round(float64(py2) - float64(py2-py1)*normalized))
		if index > 0 {
			line(img, previousX, previousY, x, y, 4, 0)
		}
		previousX, previousY = x, y
	}
	circle(img, previousX, previousY, 6, 255)
	outlineCircle(img, previousX, previousY, 6, 3, 0)
}

func outlineCircle(img *image.Gray, cx, cy, radius, width int, shade uint8) {
	outer, inner := radius*radius, (radius-width)*(radius-width)
	for y := cy - radius; y <= cy+radius; y++ {
		for x := cx - radius; x <= cx+radius; x++ {
			d := (x-cx)*(x-cx) + (y-cy)*(y-cy)
			if d <= outer && d >= inner && image.Pt(x, y).In(img.Bounds()) {
				img.SetGray(x, y, color.Gray{Y: shade})
			}
		}
	}
}

func (r *Renderer) overview(state APIState) *image.Gray {
	img := cloneGray(r.templates["overview"])
	m := state.Metrics
	now := time.Unix(int64(m.Timestamp), int64((m.Timestamp-math.Floor(m.Timestamp))*1e9))
	weekdays := []string{"日", "一", "二", "三", "四", "五", "六"}
	status := "AIDA 正常"
	if m.AIDAAgeSeconds >= 5 {
		status = fmt.Sprintf("数据延迟 %.0fs", m.AIDAAgeSeconds)
	}
	r.text(img, 620, 37, status, "small", "rm", 255)
	r.text(img, 19, 36, now.Format("15:04"), "large", "lm", 255)
	r.text(img, 178, 25, now.Format("01月02日"), "body", "lm", 255)
	r.text(img, 178, 52, "星期"+weekdays[int(now.Weekday())], "small", "lm", 255)
	r.text(img, 880, 37, uptimeText(m.UptimeSeconds), "medium", "rm", 255)

	r.text(img, 39, 225, fmt.Sprintf("%.0f", m.CPUTempC), "mega", "la", 0)
	r.text(img, 181, 279, "℃", "medium", "la", 0)
	r.text(img, 278, 224, fmt.Sprintf("%.0f", m.CPUPowerW), "large", "la", 0)
	r.text(img, 405, 246, "W", "body", "la", 0)
	r.text(img, 472, 274, fmt.Sprintf("%.2f GHz", m.CPUGHz), "medium", "ra", 0)
	r.text(img, 473, 355, fmt.Sprintf("%.0f%%", m.CPUPercent), "medium", "ra", 0)
	segmentedBar(img, image.Rect(39, 413, 473, 447), m.CPUPercent, 12)
	if m.CPUTempC >= 85 {
		fillRoundedRect(img, image.Rect(350, 105, 424, 143), 8, 255)
		r.text(img, 386, 124, "高温", "small", "mm", 0)
	}

	r.text(img, 547, 225, fmt.Sprintf("%.0f", m.GPUPowerW), "mega", "la", 0)
	r.text(img, 683, 279, "W", "medium", "la", 0)
	r.text(img, 786, 224, fmt.Sprintf("%.0f", m.GPUMHz), "large", "la", 0)
	r.text(img, 976, 246, "MHz", "body", "ra", 0)
	r.text(img, 981, 355, fmt.Sprintf("%.0f%%", m.GPUPercent), "medium", "ra", 0)
	segmentedBar(img, image.Rect(547, 413, 981, 447), m.GPUPercent, 12)
	if m.GPUTempC >= 85 {
		fillRoundedRect(img, image.Rect(858, 105, 932, 143), 8, 255)
		r.text(img, 894, 124, "高温", "small", "mm", 0)
	}

	r.text(img, 96, 653, fmt.Sprintf("%.0f%%", m.MemoryPercent), "large", "mm", 255)
	if m.MemoryPercent >= 90 {
		r.text(img, 96, 714, "内存告警", "small", "mm", 255)
	}
	r.text(img, 679, 579, fmt.Sprintf("%.1f / %.1f GB", m.MemoryUsedGB, m.MemoryTotalGB), "body", "ra", 0)
	segmentedBar(img, image.Rect(198, 631, 679, 669), m.MemoryPercent, 14)
	r.text(img, 795, 673, fmt.Sprintf("%.1f", m.DiskReadMBps), "medium", "mm", 0)
	r.text(img, 936, 673, fmt.Sprintf("%.1f", m.DiskWriteMBps), "medium", "mm", 0)
	return img
}

var detailTiles = []image.Rectangle{
	image.Rect(18, 92, 250, 250), image.Rect(270, 92, 502, 250),
	image.Rect(522, 92, 754, 250), image.Rect(774, 92, 1006, 250),
}

func (r *Renderer) detailHeader(img *image.Gray, m Metrics) {
	now := time.Unix(int64(m.Timestamp), 0)
	r.text(img, 665, 37, now.Format("15:04"), "large", "rm", 255)
	r.text(img, 1003, 37, uptimeText(m.UptimeSeconds), "body", "rm", 255)
}

func (r *Renderer) tileValues(img *image.Gray, values []string) {
	for index, value := range values {
		box := detailTiles[index]
		r.text(img, (box.Min.X+box.Max.X)/2, box.Min.Y+103, value, "large", "mm", 0)
	}
}

func (r *Renderer) cpu(state APIState, history []HistorySample) *image.Gray {
	img := cloneGray(r.templates["cpu"])
	m := state.Metrics
	r.detailHeader(img, m)
	r.tileValues(img, []string{fmt.Sprintf("%.0f", m.CPUTempC), fmt.Sprintf("%.0f", m.CPUPowerW), fmt.Sprintf("%.0f", m.CPUPercent), fmt.Sprintf("%.2f", m.CPUGHz)})
	r.trend(img, image.Rect(18, 270, 502, 738), historyValues(history, func(v Metrics) float64 { return v.CPUPercent }), "%", 0, 100, false)
	r.trend(img, image.Rect(522, 270, 1006, 738), historyValues(history, func(v Metrics) float64 { return v.CPUTempC }), "℃", 30, 100, false)
	return img
}

func (r *Renderer) gpu(state APIState, history []HistorySample) *image.Gray {
	img := cloneGray(r.templates["gpu"])
	m := state.Metrics
	r.detailHeader(img, m)
	r.tileValues(img, []string{fmt.Sprintf("%.0f", m.GPUPowerW), fmt.Sprintf("%.0f", m.GPUPercent), fmt.Sprintf("%.0f", m.GPUMHz), fmt.Sprintf("%.0f", m.GPUTempC)})
	r.trend(img, image.Rect(18, 270, 502, 738), historyValues(history, func(v Metrics) float64 { return v.GPUPercent }), "%", 0, 100, false)
	r.trend(img, image.Rect(522, 270, 1006, 738), historyValues(history, func(v Metrics) float64 { return v.GPUPowerW }), "W", 0, 100, false)
	r.text(img, 815, 720, fmt.Sprintf("最近 60 秒 · 显存占用 %.1f GB", m.GPUMemoryGB), "small", "mm", 0)
	return img
}

func (r *Renderer) network(state APIState, history []HistorySample) *image.Gray {
	img := cloneGray(r.templates["network"])
	m := state.Metrics
	r.detailHeader(img, m)
	latency := "--"
	if m.GatewayLatencyMS >= 0 {
		latency = fmt.Sprintf("%.0f", m.GatewayLatencyMS)
	}
	r.tileValues(img, []string{latency, fmt.Sprintf("%.1f", m.NetDownMbps), fmt.Sprintf("%.1f", m.NetUpMbps), fmt.Sprintf("%.0f", m.AIDAAgeSeconds)})
	gateway := m.GatewayIP
	if gateway == "" {
		gateway = "未连接"
	}
	r.text(img, 134, 233, "ms · "+gateway, "small", "mm", 0)
	down := historyValues(history, func(v Metrics) float64 { return v.NetDownMbps })
	up := historyValues(history, func(v Metrics) float64 { return v.NetUpMbps })
	downMax := math.Max(10, maxValue(down, 0)*1.25)
	upMax := math.Max(10, maxValue(up, 0)*1.25)
	r.trend(img, image.Rect(18, 270, 502, 738), down, "M", 0, downMax, true)
	r.trend(img, image.Rect(522, 270, 1006, 738), up, "M", 0, upMax, true)
	return img
}

func (r *Renderer) settings(state APIState, settings Settings) *image.Gray {
	img := cloneGray(r.templates["settings"])
	fullBoxes := []image.Rectangle{image.Rect(35, 110, 320, 205), image.Rect(370, 110, 655, 205), image.Rect(705, 110, 990, 205)}
	fullValues := []int{150, 300, 600}
	fullTitles := []string{"2 分 30 秒", "5 分钟", "10 分钟"}
	fullSubs := []string{"较少残影", "均衡", "最少闪烁"}
	for i, box := range fullBoxes {
		r.optionButton(img, box, fullTitles[i], fullSubs[i], settings.FullEvery == fullValues[i])
	}
	delayBoxes := []image.Rectangle{image.Rect(35, 252, 320, 347), image.Rect(370, 252, 655, 347), image.Rect(705, 252, 990, 347)}
	for i, value := range []int{2, 3, 5} {
		r.optionButton(img, delayBoxes[i], fmt.Sprintf("%d 秒", value), []string{"更即时", "均衡", "更省电"}[i], settings.RefreshDelay == value)
	}

	toggle := image.Rect(760, 354, 990, 395)
	ink, background := uint8(0), uint8(255)
	if settings.AutoBrightness {
		ink, background = 255, 0
	}
	fillRoundedRect(img, toggle, 10, background)
	if !settings.AutoBrightness {
		outlineRoundedRect(img, toggle, 10, 3, 0)
	}
	toggleText := "自动亮度：关"
	if settings.AutoBrightness {
		toggleText = "自动亮度：开"
	}
	r.text(img, 875, 375, toggleText, "small", "mm", ink)
	brightnessBoxes := []image.Rectangle{image.Rect(35, 403, 320, 498), image.Rect(370, 403, 655, 498), image.Rect(705, 403, 990, 498)}
	r.optionButton(img, brightnessBoxes[0], "－", "降低 2 档", false)
	r.optionButton(img, brightnessBoxes[1], fmt.Sprintf("%d / 24", settings.Brightness), "轻触切换快捷档", true)
	r.optionButton(img, brightnessBoxes[2], "＋", "提高 2 档", false)

	if !state.Lighting.Available {
		r.text(img, 989, 522, "未启用厂商适配器", "small", "ra", 0)
		r.optionButton(img, image.Rect(35, 548, 492, 650), "未启用", "默认 · 无厂商依赖", true)
		r.optionButton(img, image.Rect(532, 548, 990, 650), "可选适配器", "七彩虹 iGame / 自在星球", false)
	} else {
		lightingStatus := state.Lighting.Status
		if lightingStatus == "" {
			lightingStatus = "等待七彩虹自在星球"
		}
		if state.Lighting.Error != "" {
			lightingStatus += " · " + state.Lighting.Error
		} else if len(state.Lighting.Color) == 3 && state.Lighting.Brightness != nil {
			lightingStatus += fmt.Sprintf(" · 七彩虹自在星球 · RGB %d/%d/%d · 亮度 %d", state.Lighting.Color[0], state.Lighting.Color[1], state.Lighting.Color[2], *state.Lighting.Brightness)
		} else {
			lightingStatus += " · 七彩虹自在星球预设暂不可读"
		}
		r.text(img, 989, 522, lightingStatus, "small", "ra", 0)
		r.optionButton(img, image.Rect(35, 548, 492, 650), "常量", "跟随自在星球静态预设", settings.LightingMode == "constant")
		r.optionButton(img, image.Rect(532, 548, 990, 650), "沉浸", "屏幕取色 · 全局同步", settings.LightingMode == "immersive")
	}
	return img
}

func (r *Renderer) Render(view string, state APIState, settings Settings, history []HistorySample) *image.Gray {
	switch strings.ToLower(view) {
	case "cpu":
		return r.cpu(state, history)
	case "gpu":
		return r.gpu(state, history)
	case "network":
		return r.network(state, history)
	case "settings":
		return r.settings(state, settings)
	default:
		return r.overview(state)
	}
}

func rotateForKindle(source *image.Gray, orientation string) *image.Gray {
	destination := image.NewGray(image.Rect(0, 0, logicalHeight, logicalWidth))
	for y := 0; y < logicalHeight; y++ {
		for x := 0; x < logicalWidth; x++ {
			pixel := source.GrayAt(x, y)
			if strings.EqualFold(orientation, "R") {
				destination.SetGray(logicalHeight-1-y, x, pixel)
			} else {
				destination.SetGray(y, logicalWidth-1-x, pixel)
			}
		}
	}
	return destination
}

func writePNG(path string, img image.Image) error {
	temporary := path + ".new"
	file, err := os.Create(temporary)
	if err != nil {
		return err
	}
	encoder := png.Encoder{CompressionLevel: png.BestSpeed}
	err = encoder.Encode(file, img)
	closeErr := file.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(temporary, path)
}
