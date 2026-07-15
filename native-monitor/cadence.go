package main

import "time"

// remainingCycleDelay keeps RefreshDelay as the start-to-start refresh period.
// Fetching, rendering, PNG encoding and eips time are therefore included in the
// configured period instead of being added after it.
func remainingCycleDelay(started time.Time, refreshSeconds int) time.Duration {
	period := time.Duration(refreshSeconds) * time.Second
	remaining := period - time.Since(started)
	if remaining < 50*time.Millisecond {
		return 50 * time.Millisecond
	}
	return remaining
}
