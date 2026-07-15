//go:build linux

package main

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	evSyn          = 0
	evKey          = 1
	evAbs          = 3
	absX           = 0
	absY           = 1
	absMTPositionX = 53
	absMTPositionY = 54
	btnTouch       = 330
	evIOCGrab      = 0x40044590
	physicalWidth  = 758
	physicalHeight = 1024
)

type inputEvent struct {
	Sec   int32
	Usec  int32
	Type  uint16
	Code  uint16
	Value int32
}

type App struct {
	root         string
	orientation  string
	settingsPath string
	viewPath     string
	imagePath    string
	readyPath    string
	stopPath     string
	serverURL    string
	renderer     *Renderer
	client       *http.Client

	mu           sync.Mutex
	settings     Settings
	view         string
	state        APIState
	history      []HistorySample
	forceFull    bool
	forceRefresh chan struct{}
	stop         chan struct{}
	stopped      bool
	returnHome   bool
}

func defaultSettings() Settings {
	return Settings{RefreshDelay: 2, FullEvery: 600, Brightness: 12, LightingMode: "constant"}
}

func loadSettings(path string) Settings {
	settings := defaultSettings()
	data, err := os.ReadFile(path)
	if err != nil {
		return settings
	}
	for _, raw := range strings.Split(string(data), "\n") {
		parts := strings.SplitN(strings.TrimSpace(raw), "=", 2)
		if len(parts) != 2 {
			continue
		}
		if parts[0] == "lighting_mode" {
			if parts[1] == "constant" || parts[1] == "immersive" {
				settings.LightingMode = parts[1]
			}
			continue
		}
		value, err := strconv.Atoi(parts[1])
		if err != nil {
			continue
		}
		switch parts[0] {
		case "refresh_delay":
			if value == 2 || value == 3 || value == 5 {
				settings.RefreshDelay = value
			}
		case "full_every":
			if value == 150 || value == 300 || value == 600 {
				settings.FullEvery = value
			}
		case "brightness":
			if value >= 0 && value <= 24 {
				settings.Brightness = value
			}
		case "auto_brightness":
			settings.AutoBrightness = value == 1
		}
	}
	return settings
}

func saveSettings(path string, settings Settings) error {
	temporary := path + ".new"
	auto := 0
	if settings.AutoBrightness {
		auto = 1
	}
	content := fmt.Sprintf("refresh_delay=%d\nfull_every=%d\nbrightness=%d\nauto_brightness=%d\nlighting_mode=%s\n", settings.RefreshDelay, settings.FullEvery, settings.Brightness, auto, settings.LightingMode)
	if err := os.WriteFile(temporary, []byte(content), 0644); err != nil {
		return err
	}
	return os.Rename(temporary, path)
}

func metricsEndpoint(raw string) (string, error) {
	parsed, err := url.Parse(strings.TrimSpace(raw))
	if err != nil {
		return "", err
	}
	parsed.Path = "/api/v1/state"
	parsed.RawQuery = ""
	parsed.Fragment = ""
	return parsed.String(), nil
}

func NewApp(root, orientation string) (*App, error) {
	data, err := os.ReadFile(filepath.Join(root, "server_url.txt"))
	if err != nil {
		return nil, err
	}
	endpoint, err := metricsEndpoint(string(data))
	if err != nil {
		return nil, err
	}
	renderer, err := NewRenderer(filepath.Join(root, "assets"))
	if err != nil {
		return nil, err
	}
	settingsPath := filepath.Join(root, "settings.conf")
	app := &App{
		root: root, orientation: strings.ToUpper(orientation), settingsPath: settingsPath,
		viewPath: "/tmp/pcmonitor.view", imagePath: "/tmp/pcmonitor.png", readyPath: "/tmp/pcmonitor-native.ready", stopPath: "/tmp/pcmonitor.stop",
		serverURL: endpoint, renderer: renderer, client: &http.Client{Timeout: 5 * time.Second}, settings: loadSettings(settingsPath), view: "overview",
		forceFull: true, forceRefresh: make(chan struct{}, 1), stop: make(chan struct{}),
	}
	_ = os.WriteFile(app.viewPath, []byte("overview\n"), 0644)
	return app, nil
}

func (app *App) snapshot() (string, Settings, APIState, []HistorySample, bool) {
	app.mu.Lock()
	defer app.mu.Unlock()
	history := append([]HistorySample(nil), app.history...)
	force := app.forceFull
	app.forceFull = false
	return app.view, app.settings, app.state, history, force
}

func (app *App) updateState(state APIState) {
	app.mu.Lock()
	defer app.mu.Unlock()
	app.state = state
	timestamp := state.Metrics.Timestamp
	if len(app.history) == 0 || timestamp > app.history[len(app.history)-1].At+0.01 {
		app.history = append(app.history, HistorySample{At: timestamp, Metrics: state.Metrics})
	}
	cutoff := timestamp - 60
	first := 0
	for first < len(app.history) && app.history[first].At < cutoff {
		first++
	}
	if first > 0 {
		app.history = append([]HistorySample(nil), app.history[first:]...)
	}
}

func (app *App) requestRefresh(full bool) {
	app.mu.Lock()
	if full {
		app.forceFull = true
	}
	app.mu.Unlock()
	select {
	case app.forceRefresh <- struct{}{}:
	default:
	}
}

func (app *App) setView(view string) {
	app.mu.Lock()
	changed := view != app.view
	app.view = view
	if changed {
		app.forceFull = true
	}
	app.mu.Unlock()
	_ = os.WriteFile(app.viewPath, []byte(view+"\n"), 0644)
	app.requestRefresh(false)
}

func (app *App) setSettings(settings Settings) error {
	if err := saveSettings(app.settingsPath, settings); err != nil {
		return err
	}
	app.mu.Lock()
	app.settings = settings
	app.mu.Unlock()
	app.requestRefresh(false)
	return nil
}

func (app *App) fetchState() (APIState, error) {
	app.mu.Lock()
	mode := app.settings.LightingMode
	lightingAvailable := app.state.Lighting.Available
	app.mu.Unlock()
	parsed, err := url.Parse(app.serverURL)
	if err != nil {
		return APIState{}, err
	}
	query := parsed.Query()
	if lightingAvailable {
		query.Set("lighting_mode", mode)
	}
	query.Set("client", "kindle-native-2")
	parsed.RawQuery = query.Encode()
	response, err := app.client.Get(parsed.String())
	if err != nil {
		return APIState{}, err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return APIState{}, fmt.Errorf("http status %d", response.StatusCode)
	}
	var state APIState
	decoder := json.NewDecoder(io.LimitReader(response.Body, 128*1024))
	if err := decoder.Decode(&state); err != nil {
		return APIState{}, err
	}
	if state.Version < 2 {
		return APIState{}, fmt.Errorf("api version %d", state.Version)
	}
	return state, nil
}

func (app *App) applyAutomaticBrightness() {
	app.mu.Lock()
	settings := app.settings
	app.mu.Unlock()
	if !settings.AutoBrightness {
		return
	}
	target := automaticBrightnessTarget()
	if settings.Brightness == target {
		return
	}
	if applyBrightness(target) != nil {
		return
	}
	settings.Brightness = target
	_ = app.setSettings(settings)
}

func display(path string, full bool) error {
	args := []string{"-g", path}
	if full {
		args = []string{"-f", "-g", path}
	}
	return exec.Command("eips", args...).Run()
}

func (app *App) renderOnline(lastFull *time.Time) error {
	view, settings, state, history, force := app.snapshot()
	image := app.renderer.Render(view, state, settings, history)
	if err := writePNG(app.imagePath, rotateForKindle(image, app.orientation)); err != nil {
		return err
	}
	full := force || lastFull.IsZero() || time.Since(*lastFull) >= time.Duration(settings.FullEvery)*time.Second
	if err := display(app.imagePath, full); err != nil {
		return err
	}
	if full {
		*lastFull = time.Now()
	}
	return nil
}

func (app *App) renderOffline(lastClockMinute *string, clockForceFull *bool) {
	minute := time.Now().Format("200601021504")
	if minute == *lastClockMinute {
		return
	}
	clock := filepath.Join(app.root, "bin", "clock-render")
	if err := exec.Command(clock, app.orientation, app.imagePath).Run(); err != nil {
		return
	}
	full := *clockForceFull || time.Now().Minute()%10 == 0
	if display(app.imagePath, full) == nil {
		*lastClockMinute = minute
		*clockForceFull = false
	}
}

func (app *App) renderLoop() {
	lastFull := time.Time{}
	failures := 0
	offline := false
	lastClockMinute := ""
	clockForceFull := true
	delay := time.Duration(0)
	for {
		select {
		case <-app.stop:
			return
		case <-app.forceRefresh:
		case <-time.After(delay):
		}
		cycleStarted := time.Now()
		app.applyAutomaticBrightness()
		state, err := app.fetchState()
		if err == nil {
			app.updateState(state)
			if failures > 0 || offline {
				app.requestRefresh(true)
			}
			failures = 0
			offline = false
			lastClockMinute = ""
			_ = app.renderOnline(&lastFull)
			app.mu.Lock()
			seconds := app.settings.RefreshDelay
			app.mu.Unlock()
			delay = remainingCycleDelay(cycleStarted, seconds)
			continue
		}
		failures++
		if failures >= 3 {
			offline = true
			if failures == 3 {
				clockForceFull = true
			}
			app.renderOffline(&lastClockMinute, &clockForceFull)
			delay = 8 * time.Second
		} else {
			delay = 2 * time.Second
		}
	}
}

func findTouchDevice() (string, error) {
	file, err := os.Open("/proc/bus/input/devices")
	if err != nil {
		return "", err
	}
	defer file.Close()
	var name, handlers string
	check := func() string {
		lower := strings.ToLower(name)
		if !strings.Contains(lower, "touch") && !strings.Contains(lower, "cyttsp") && !strings.Contains(lower, "zforce") && !strings.Contains(lower, "elan") {
			return ""
		}
		for _, handler := range strings.Fields(handlers) {
			if strings.HasPrefix(handler, "event") {
				return filepath.Join("/dev/input", handler)
			}
		}
		return ""
	}
	scanner := bufio.NewScanner(file)
	for scanner.Scan() {
		line := scanner.Text()
		if line == "" {
			if device := check(); device != "" {
				return device, nil
			}
			name, handlers = "", ""
			continue
		}
		if strings.HasPrefix(line, "N: Name=") {
			name = strings.Trim(strings.TrimPrefix(line, "N: Name="), "\"")
		}
		if strings.HasPrefix(line, "H: Handlers=") {
			handlers = strings.TrimSpace(strings.TrimPrefix(line, "H: Handlers="))
		}
	}
	if device := check(); device != "" {
		return device, nil
	}
	return "", fmt.Errorf("touchscreen input device not found")
}

func grab(file *os.File, enabled bool) error {
	value := uintptr(0)
	if enabled {
		value = 1
	}
	_, _, errno := syscall.Syscall(syscall.SYS_IOCTL, file.Fd(), evIOCGrab, value)
	if errno != 0 {
		return errno
	}
	return nil
}

func logicalPoint(x, y int, orientation string) (int, int) {
	if strings.EqualFold(orientation, "R") {
		return y, logicalHeight - 1 - x
	}
	return logicalWidth - 1 - y, x
}

func optionIndex(x int) int {
	switch {
	case x >= 35 && x <= 320:
		return 0
	case x >= 370 && x <= 655:
		return 1
	case x >= 705 && x <= 990:
		return 2
	default:
		return -1
	}
}

func applyBrightness(value int) error {
	if value < 0 {
		value = 0
	}
	if value > 24 {
		value = 24
	}
	return exec.Command("lipc-set-prop", "com.lab126.powerd", "flIntensity", strconv.Itoa(value)).Run()
}

func readBrightness(fallback int) int {
	output, err := exec.Command("lipc-get-prop", "com.lab126.powerd", "flIntensity").Output()
	if err != nil {
		return fallback
	}
	value, err := strconv.Atoi(strings.TrimSpace(string(output)))
	if err != nil || value < 0 || value > 24 {
		return fallback
	}
	return value
}

func automaticBrightnessTarget() int {
	hour := time.Now().Hour()
	if hour >= 8 && hour < 22 {
		return 16
	}
	return 6
}

func nextBrightnessPreset(current int) int {
	for _, preset := range []int{0, 6, 12, 18, 24} {
		if preset > current {
			return preset
		}
	}
	return 0
}

func (app *App) handleTap(lx, ly int) (bool, error) {
	app.mu.Lock()
	view := app.view
	settings := app.settings
	lightingAvailable := app.state.Lighting.Available
	app.mu.Unlock()
	if view == "settings" {
		if ly < 78 {
			app.setView("overview")
			return false, nil
		}
		index := optionIndex(lx)
		if ly >= 110 && ly <= 215 && index >= 0 {
			settings.FullEvery = []int{150, 300, 600}[index]
			return false, app.setSettings(settings)
		}
		if ly >= 252 && ly <= 360 && index >= 0 {
			settings.RefreshDelay = []int{2, 3, 5}[index]
			return false, app.setSettings(settings)
		}
		if ly >= 350 && ly <= 400 && lx >= 705 {
			settings.AutoBrightness = !settings.AutoBrightness
			if settings.AutoBrightness {
				settings.Brightness = automaticBrightnessTarget()
				if err := applyBrightness(settings.Brightness); err != nil {
					return false, err
				}
			}
			return false, app.setSettings(settings)
		}
		if ly >= 403 && ly <= 510 && index >= 0 {
			brightness := settings.Brightness
			switch index {
			case 0:
				brightness -= 2
			case 1:
				brightness = nextBrightnessPreset(brightness)
			case 2:
				brightness += 2
			}
			if brightness < 0 {
				brightness = 0
			}
			if brightness > 24 {
				brightness = 24
			}
			if err := applyBrightness(brightness); err != nil {
				return false, err
			}
			settings.Brightness = brightness
			settings.AutoBrightness = false
			return false, app.setSettings(settings)
		}
		if ly >= 548 && ly <= 665 {
			if !lightingAvailable {
				return false, nil
			}
			if lx >= 35 && lx <= 492 {
				settings.LightingMode = "constant"
			} else if lx >= 532 && lx <= 990 {
				settings.LightingMode = "immersive"
			} else {
				return false, nil
			}
			return false, app.setSettings(settings)
		}
		if ly >= 680 {
			switch {
			case lx < logicalWidth/3:
				app.requestRefresh(true)
			case lx < logicalWidth*2/3:
				app.setView("overview")
			default:
				return true, nil
			}
			return false, nil
		}
		return false, nil
	}
	if view == "network" {
		if ly < 86 && lx >= 900 {
			settings.Brightness = readBrightness(settings.Brightness)
			_ = app.setSettings(settings)
			app.setView("settings")
		} else if ly < 86 {
			app.setView("overview")
		}
		return false, nil
	}
	switch {
	case ly < 86 && lx >= 900:
		settings.Brightness = readBrightness(settings.Brightness)
		_ = app.setSettings(settings)
		app.setView("settings")
	case ly < 86:
		app.setView("overview")
	case ly >= 86 && ly <= 545 && lx < logicalWidth/2:
		app.setView("cpu")
	case ly >= 86 && ly <= 545:
		app.setView("gpu")
	case ly >= 545 && lx >= 705:
		app.setView("network")
	}
	return false, nil
}

func (app *App) requestStop(home bool) {
	app.mu.Lock()
	if app.stopped {
		app.mu.Unlock()
		return
	}
	app.stopped = true
	app.returnHome = home
	close(app.stop)
	app.mu.Unlock()
	_ = os.WriteFile(app.stopPath, []byte("stop\n"), 0644)
}

func (app *App) touchLoop(file *os.File) bool {
	var event inputEvent
	x, y := physicalWidth/2, physicalHeight/2
	touching := false
	pressStarted := time.Time{}
	lastTap := time.Time{}
	for {
		if err := binary.Read(file, binary.LittleEndian, &event); err != nil {
			return false
		}
		switch event.Type {
		case evAbs:
			switch event.Code {
			case absX, absMTPositionX:
				x = int(event.Value)
			case absY, absMTPositionY:
				y = int(event.Value)
			}
		case evKey:
			if event.Code != btnTouch {
				continue
			}
			if event.Value == 1 {
				touching = true
				pressStarted = time.Now()
				continue
			}
			if event.Value == 0 && touching {
				touching = false
				lx, ly := logicalPoint(x, y, app.orientation)
				if time.Since(pressStarted) >= 2*time.Second && lx < 180 && ly < 86 {
					return true
				}
				if time.Since(lastTap) < 300*time.Millisecond {
					continue
				}
				lastTap = time.Now()
				exit, err := app.handleTap(lx, ly)
				if err != nil {
					fmt.Fprintln(os.Stderr, err)
				}
				if exit {
					return true
				}
			}
		case evSyn:
		}
	}
}

func restoreHome() {
	_ = exec.Command("lipc-set-prop", "com.lab126.powerd", "preventScreenSaver", "0").Run()
	_ = exec.Command("lipc-set-prop", "com.lab126.winmgr", "orientationLock", "U").Run()
	time.Sleep(200 * time.Millisecond)
	_ = exec.Command("lipc-set-prop", "com.lab126.appmgrd", "start", "app://com.lab126.booklet.home").Run()
}

func main() {
	orientation := "L"
	root := "/mnt/us/extensions/pcmonitor"
	if len(os.Args) > 1 {
		orientation = os.Args[1]
	}
	if len(os.Args) > 2 {
		root = os.Args[2]
	}
	app, err := NewApp(root, orientation)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	device, err := findTouchDevice()
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	file, err := os.Open(device)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	if err := grab(file, true); err != nil {
		file.Close()
		fmt.Fprintln(os.Stderr, "cannot grab touchscreen:", err)
		os.Exit(1)
	}
	_ = os.WriteFile(app.readyPath, []byte(device+"\n"), 0644)
	go app.renderLoop()
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, syscall.SIGTERM, syscall.SIGINT, syscall.SIGHUP)
	go func() { <-signals; app.requestStop(false); _ = file.Close() }()
	home := app.touchLoop(file)
	if home {
		app.requestStop(true)
	} else {
		// An unexpected input-device error should let the supervisor restart us.
		// SIGTERM/HUP already called requestStop and created the persistent stop flag.
		app.mu.Lock()
		if !app.stopped {
			app.stopped = true
			close(app.stop)
		}
		app.mu.Unlock()
	}
	_ = grab(file, false)
	_ = file.Close()
	_ = os.Remove(app.readyPath)
	if home {
		restoreHome()
	}
}
