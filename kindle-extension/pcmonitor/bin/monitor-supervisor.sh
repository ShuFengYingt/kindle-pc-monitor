#!/bin/sh

ROOT="/mnt/us/extensions/pcmonitor"
ORIENTATION="${1:-L}"
STOPFILE="/tmp/pcmonitor.stop"
PIDFILE="/tmp/pcmonitor.pid"
SUPERVISORPIDFILE="/tmp/pcmonitor-supervisor.pid"
READYFILE="/tmp/pcmonitor-native.ready"
MONITORLOG="$ROOT/monitor.log"
RUNTIME="/tmp/pcmonitor-native"

stop_supervisor() {
    touch "$STOPFILE"
    if [ -f "$PIDFILE" ]; then
        kill "$(cat "$PIDFILE")" 2>/dev/null
    fi
    rm -f "$SUPERVISORPIDFILE" "$READYFILE"
    exit 0
}

trap 'stop_supervisor' HUP INT TERM
rm -f "$STOPFILE"

while [ ! -f "$STOPFILE" ]; do
    cp "$ROOT/bin/pcmonitor-native" "$RUNTIME" || exit 1
    chmod 755 "$RUNTIME"
    "$RUNTIME" "$ORIENTATION" "$ROOT" >>"$MONITORLOG" 2>&1 &
    CHILD=$!
    echo "$CHILD" > "$PIDFILE"
    wait "$CHILD"
    STATUS=$?
    rm -f "$PIDFILE" "$READYFILE"
    [ -f "$STOPFILE" ] && break
    printf '%s native monitor exited status=%s; restarting in 2s\n' \
        "$(date '+%Y-%m-%d %H:%M:%S')" "$STATUS" >>"$MONITORLOG"
    sleep 2
done

rm -f "$PIDFILE" "$SUPERVISORPIDFILE" "$READYFILE" "$RUNTIME"
exit 0
