//go:build windows

package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"time"
)

func main() {
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "usage: native-monitor.exe ASSET_ROOT OUTPUT.png [view]")
		os.Exit(2)
	}
	view := "overview"
	if len(os.Args) > 3 {
		view = os.Args[3]
	}
	renderer, err := NewRenderer(os.Args[1])
	if err != nil {
		panic(err)
	}
	brightness := 160
	state := APIState{Version: 2, ServerTime: float64(time.Now().Unix()), Metrics: Metrics{
		Timestamp: float64(time.Now().Unix()), UptimeSeconds: 93784, CPUTempC: 67, CPUPowerW: 74, CPUPercent: 58, CPUGHz: 5.21,
		GPUPowerW: 186, GPUPercent: 97, GPUMHz: 2890, GPUTempC: 71, GPUMemoryGB: 7.4, MemoryPercent: 56, MemoryUsedGB: 17.9, MemoryTotalGB: 31.9,
		DiskReadMBps: 3.6, DiskWriteMBps: 14.5, NetDownMbps: 18.2, NetUpMbps: 2.7, GatewayLatencyMS: 2, AIDAAgeSeconds: 1, GatewayIP: "192.0.2.1",
	}, Lighting: LightingState{Requested: "constant", Effective: "constant", Status: "已连接", Color: []int{255, 80, 17}, Brightness: &brightness}}
	history := make([]HistorySample, 0, 30)
	for i := 0; i < 30; i++ {
		m := state.Metrics
		m.CPUPercent = 35 + float64((i*17)%55)
		m.CPUTempC = 55 + float64((i*7)%20)
		m.GPUPercent = 50 + float64((i*13)%49)
		m.GPUPowerW = 100 + float64((i*29)%90)
		m.NetDownMbps = float64((i * 11) % 30)
		m.NetUpMbps = float64((i * 5) % 10)
		history = append(history, HistorySample{At: float64(time.Now().Unix() - int64((29-i)*2)), Metrics: m})
	}
	settings := Settings{RefreshDelay: 2, FullEvery: 600, Brightness: 10, LightingMode: "constant"}
	img := renderer.Render(view, state, settings, history)
	if err := writePNG(os.Args[2], img); err != nil {
		panic(err)
	}
	manifest, _ := json.Marshal(map[string]string{"view": view, "asset_root": filepath.Clean(os.Args[1])})
	fmt.Println(string(manifest))
}
