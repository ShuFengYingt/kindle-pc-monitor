package main

import (
	"path/filepath"
	"testing"
	"time"
)

func testState() APIState {
	brightness := 160
	return APIState{
		Version: 2,
		Metrics: Metrics{
			Timestamp: float64(time.Now().Unix()), UptimeSeconds: 93784,
			CPUTempC: 67, CPUPowerW: 74, CPUPercent: 58, CPUGHz: 5.21,
			GPUPowerW: 186, GPUPercent: 97, GPUMHz: 2890, GPUTempC: 71, GPUMemoryGB: 7.4,
			MemoryPercent: 56, MemoryUsedGB: 17.9, MemoryTotalGB: 31.9,
			DiskReadMBps: 3.6, DiskWriteMBps: 14.5, NetDownMbps: 18.2, NetUpMbps: 2.7,
			GatewayLatencyMS: 2, AIDAAgeSeconds: 1, GatewayIP: "192.0.2.1",
		},
		Lighting: LightingState{Available: true, Provider: "colorful_igame", Requested: "constant", Status: "已连接", Color: []int{255, 80, 17}, Brightness: &brightness},
	}
}

func TestSettingsWithoutLightingAdapter(t *testing.T) {
	assets := filepath.Join("..", "kindle-extension", "pcmonitor", "assets")
	renderer, err := NewRenderer(assets)
	if err != nil {
		t.Fatal(err)
	}
	state := testState()
	state.Lighting = LightingState{Available: false, Provider: "none"}
	img := renderer.Render("settings", state, Settings{RefreshDelay: 2, FullEvery: 600, Brightness: 12}, nil)
	if img.Bounds().Dx() != logicalWidth || img.Bounds().Dy() != logicalHeight {
		t.Fatalf("settings bounds = %v", img.Bounds())
	}
}

func TestRenderAllViews(t *testing.T) {
	assets := filepath.Join("..", "kindle-extension", "pcmonitor", "assets")
	renderer, err := NewRenderer(assets)
	if err != nil {
		t.Fatal(err)
	}
	state := testState()
	settings := Settings{RefreshDelay: 2, FullEvery: 600, Brightness: 10, LightingMode: "constant"}
	history := []HistorySample{{At: state.Metrics.Timestamp - 2, Metrics: state.Metrics}, {At: state.Metrics.Timestamp, Metrics: state.Metrics}}
	for _, view := range []string{"overview", "cpu", "gpu", "network", "settings"} {
		img := renderer.Render(view, state, settings, history)
		if img.Bounds().Dx() != logicalWidth || img.Bounds().Dy() != logicalHeight {
			t.Fatalf("%s bounds = %v", view, img.Bounds())
		}
		black, white := 0, 0
		for _, pixel := range img.Pix {
			if pixel < 32 {
				black++
			}
			if pixel > 223 {
				white++
			}
		}
		if black < 10000 || white < 10000 {
			t.Fatalf("%s appears blank: black=%d white=%d", view, black, white)
		}
	}
}

func TestRotationDimensions(t *testing.T) {
	assets := filepath.Join("..", "kindle-extension", "pcmonitor", "assets")
	renderer, err := NewRenderer(assets)
	if err != nil {
		t.Fatal(err)
	}
	img := renderer.Render("overview", testState(), Settings{RefreshDelay: 2, FullEvery: 600, Brightness: 12, LightingMode: "constant"}, nil)
	for _, orientation := range []string{"L", "R"} {
		rotated := rotateForKindle(img, orientation)
		if rotated.Bounds().Dx() != 758 || rotated.Bounds().Dy() != 1024 {
			t.Fatalf("%s bounds = %v", orientation, rotated.Bounds())
		}
	}
}

func TestRemainingCycleDelayIncludesWorkTime(t *testing.T) {
	delay := remainingCycleDelay(time.Now().Add(-750*time.Millisecond), 2)
	if delay < 1150*time.Millisecond || delay > 1350*time.Millisecond {
		t.Fatalf("delay = %v, want about 1.25s", delay)
	}
}

func TestRemainingCycleDelayHasMinimum(t *testing.T) {
	delay := remainingCycleDelay(time.Now().Add(-3*time.Second), 2)
	if delay != 50*time.Millisecond {
		t.Fatalf("delay = %v, want 50ms", delay)
	}
}
