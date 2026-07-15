#!/bin/sh

PIDFILE="/tmp/pcmonitor.pid"
TOUCHPIDFILE="/tmp/pcmonitor-touch.pid"
SUPERVISORPIDFILE="/tmp/pcmonitor-supervisor.pid"
STOPFILE="/tmp/pcmonitor.stop"
READYFILE="/tmp/pcmonitor-native.ready"

touch "$STOPFILE"

# Stop the touchscreen owner first so the Kindle UI can receive input again.
if [ -f "$PIDFILE" ]; then
    PID="$(cat "$PIDFILE")"
    kill "$PID" 2>/dev/null
    for WAIT in 1 2 3 4 5; do
        kill -0 "$PID" 2>/dev/null || break
        sleep 1
    done
fi
if [ -f "$TOUCHPIDFILE" ]; then
    kill "$(cat "$TOUCHPIDFILE")" 2>/dev/null
fi
if [ -f "$SUPERVISORPIDFILE" ]; then
    kill "$(cat "$SUPERVISORPIDFILE")" 2>/dev/null
fi

rm -f "$PIDFILE" "$TOUCHPIDFILE" "$SUPERVISORPIDFILE" "$READYFILE" \
    /tmp/pcmonitor-native /tmp/pcmonitor-touch /tmp/pcmonitor-clock \
    /tmp/pcmonitor.png /tmp/pcmonitor.png.new

lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
lipc-set-prop com.lab126.winmgr orientationLock U 2>/dev/null
sleep 1
# Do not clear the framebuffer here: that was the source of the white screen.
# Explicitly ask the Amazon framework to repaint the Home booklet instead.
lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home 2>/dev/null
exit 0
