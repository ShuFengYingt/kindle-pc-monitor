package main

import (
	"fmt"
	"image"
	"image/color"
	"image/png"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"time"
)

const (
	logicalWidth  = 1024
	logicalHeight = 758
)

var glyphs = map[rune][7]uint8{
	' ': {0, 0, 0, 0, 0, 0, 0},
	'-': {0, 0, 0, 31, 0, 0, 0},
	'.': {0, 0, 0, 0, 0, 6, 6},
	'0': {14, 17, 19, 21, 25, 17, 14},
	'1': {4, 12, 4, 4, 4, 4, 14},
	'2': {14, 17, 1, 2, 4, 8, 31},
	'3': {30, 1, 1, 14, 1, 1, 30},
	'4': {2, 6, 10, 18, 31, 2, 2},
	'5': {31, 16, 16, 30, 1, 1, 30},
	'6': {14, 16, 16, 30, 17, 17, 14},
	'7': {31, 1, 2, 4, 8, 8, 8},
	'8': {14, 17, 17, 14, 17, 17, 14},
	'9': {14, 17, 17, 15, 1, 1, 14},
	'A': {14, 17, 17, 31, 17, 17, 17},
	'B': {30, 17, 17, 30, 17, 17, 30},
	'C': {14, 17, 16, 16, 16, 17, 14},
	'D': {30, 17, 17, 17, 17, 17, 30},
	'E': {31, 16, 16, 30, 16, 16, 31},
	'F': {31, 16, 16, 30, 16, 16, 16},
	'G': {14, 17, 16, 23, 17, 17, 14},
	'H': {17, 17, 17, 31, 17, 17, 17},
	'I': {14, 4, 4, 4, 4, 4, 14},
	'J': {7, 2, 2, 2, 18, 18, 12},
	'K': {17, 18, 20, 24, 20, 18, 17},
	'L': {16, 16, 16, 16, 16, 16, 31},
	'M': {17, 27, 21, 21, 17, 17, 17},
	'N': {17, 25, 21, 19, 17, 17, 17},
	'O': {14, 17, 17, 17, 17, 17, 14},
	'P': {30, 17, 17, 30, 16, 16, 16},
	'Q': {14, 17, 17, 17, 21, 18, 13},
	'R': {30, 17, 17, 30, 20, 18, 17},
	'S': {15, 16, 16, 14, 1, 1, 30},
	'T': {31, 4, 4, 4, 4, 4, 4},
	'U': {17, 17, 17, 17, 17, 17, 14},
	'V': {17, 17, 17, 17, 17, 10, 4},
	'W': {17, 17, 17, 21, 21, 21, 10},
	'X': {17, 17, 10, 4, 10, 17, 17},
	'Y': {17, 17, 10, 4, 4, 4, 4},
	'Z': {31, 1, 2, 4, 8, 16, 31},
}

var sevenSegments = map[byte]string{
	'0': "abcdef",
	'1': "bc",
	'2': "abdeg",
	'3': "abcdg",
	'4': "bcfg",
	'5': "acdfg",
	'6': "acdefg",
	'7': "abc",
	'8': "abcdefg",
	'9': "abcdfg",
}

func fill(img *image.Gray, rectangle image.Rectangle, shade uint8) {
	for y := rectangle.Min.Y; y < rectangle.Max.Y; y++ {
		for x := rectangle.Min.X; x < rectangle.Max.X; x++ {
			if image.Pt(x, y).In(img.Bounds()) {
				img.SetGray(x, y, color.Gray{Y: shade})
			}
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

func textWidth(text string, scale int) int {
	if text == "" {
		return 0
	}
	return len([]rune(text))*6*scale - scale
}

func drawText(img *image.Gray, x, y, scale int, text string, shade uint8) {
	for _, character := range strings.ToUpper(text) {
		glyph, ok := glyphs[character]
		if !ok {
			glyph = glyphs[' ']
		}
		for row, bits := range glyph {
			for column := 0; column < 5; column++ {
				if bits&(1<<uint(4-column)) != 0 {
					fill(img, image.Rect(x+column*scale, y+row*scale, x+(column+1)*scale, y+(row+1)*scale), shade)
				}
			}
		}
		x += 6 * scale
	}
}

func centeredText(img *image.Gray, y, scale int, text string, shade uint8) {
	drawText(img, (logicalWidth-textWidth(text, scale))/2, y, scale, text, shade)
}

func drawDigit(img *image.Gray, x, y int, digit byte) {
	const (
		width     = 150
		height    = 270
		thickness = 22
	)
	active := sevenSegments[digit]
	has := func(segment byte) bool { return strings.ContainsRune(active, rune(segment)) }
	segments := map[byte]image.Rectangle{
		'a': image.Rect(x+thickness, y, x+width-thickness, y+thickness),
		'b': image.Rect(x+width-thickness, y+thickness, x+width, y+height/2-thickness/2),
		'c': image.Rect(x+width-thickness, y+height/2+thickness/2, x+width, y+height-thickness),
		'd': image.Rect(x+thickness, y+height-thickness, x+width-thickness, y+height),
		'e': image.Rect(x, y+height/2+thickness/2, x+thickness, y+height-thickness),
		'f': image.Rect(x, y+thickness, x+thickness, y+height/2-thickness/2),
		'g': image.Rect(x+thickness, y+height/2-thickness/2, x+width-thickness, y+height/2+thickness/2),
	}
	for segment, rectangle := range segments {
		shade := uint8(226)
		if has(segment) {
			shade = 0
		}
		fill(img, rectangle, shade)
	}
}

func batteryLevel() int {
	output, err := exec.Command("lipc-get-prop", "com.lab126.powerd", "battLevel").Output()
	if err != nil {
		return -1
	}
	level, err := strconv.Atoi(strings.TrimSpace(string(output)))
	if err != nil {
		return -1
	}
	return level
}

func renderClock(now time.Time) *image.Gray {
	img := image.NewGray(image.Rect(0, 0, logicalWidth, logicalHeight))
	fill(img, img.Bounds(), 255)
	fill(img, image.Rect(0, 0, logicalWidth, 82), 0)
	drawText(img, 24, 25, 5, "PC OFFLINE", 255)
	right := "AUTO RECONNECT"
	drawText(img, logicalWidth-24-textWidth(right, 4), 29, 4, right, 255)

	timeText := now.Format("1504")
	startX := 144
	digitY := 166
	drawDigit(img, startX, digitY, timeText[0])
	drawDigit(img, startX+172, digitY, timeText[1])
	circle(img, startX+357, digitY+92, 12, 0)
	circle(img, startX+357, digitY+178, 12, 0)
	drawDigit(img, startX+392, digitY, timeText[2])
	drawDigit(img, startX+564, digitY, timeText[3])

	weekdays := []string{"SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"}
	dateText := now.Format("2006.01.02") + "  " + weekdays[int(now.Weekday())]
	centeredText(img, 494, 7, dateText, 0)
	fill(img, image.Rect(116, 580, 908, 583), 0)
	centeredText(img, 616, 4, "WAITING FOR PC", 0)
	centeredText(img, 657, 3, "MONITOR WILL RESUME AUTOMATICALLY", 0)

	level := batteryLevel()
	if level >= 0 {
		battery := fmt.Sprintf("KINDLE BATTERY %d", level)
		drawText(img, 24, 716, 3, battery, 0)
	}
	drawText(img, logicalWidth-24-textWidth("HOLD TOP LEFT TO EXIT", 3), 716, 3, "HOLD TOP LEFT TO EXIT", 0)
	return img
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

func main() {
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "usage: clock-render L|R output.png")
		os.Exit(2)
	}
	orientation := strings.ToUpper(os.Args[1])
	output := os.Args[2]
	temporary := output + ".new"
	file, err := os.Create(temporary)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	encoder := png.Encoder{CompressionLevel: png.BestSpeed}
	err = encoder.Encode(file, rotateForKindle(renderClock(time.Now()), orientation))
	closeErr := file.Close()
	if err != nil || closeErr != nil {
		fmt.Fprintln(os.Stderr, err, closeErr)
		os.Exit(1)
	}
	if err := os.Rename(temporary, output); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
