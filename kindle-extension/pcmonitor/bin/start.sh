#!/bin/sh

ROOT="/mnt/us/extensions/pcmonitor"
PIDFILE="/tmp/pcmonitor.pid"
TOUCHPIDFILE="/tmp/pcmonitor-touch.pid"
SUPERVISORPIDFILE="/tmp/pcmonitor-supervisor.pid"
STOPFILE="/tmp/pcmonitor.stop"
READYFILE="/tmp/pcmonitor-native.ready"
LOGFILE="$ROOT/monitor.log"
ORIENTATION="${1:-L}"
SETTINGSFILE="$ROOT/settings.conf"

if [ ! -f "$SETTINGSFILE" ]; then
    printf 'refresh_delay=2\nfull_every=600\nbrightness=12\nauto_brightness=0\nlighting_mode=constant\n' > "$SETTINGSFILE"
fi

touch "$STOPFILE"
if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null
fi
if [ -f "$TOUCHPIDFILE" ]; then
    kill "$(cat "$TOUCHPIDFILE")" 2>/dev/null
fi
if [ -f "$SUPERVISORPIDFILE" ]; then
    kill "$(cat "$SUPERVISORPIDFILE")" 2>/dev/null
fi
sleep 1
rm -f "$PIDFILE" "$TOUCHPIDFILE" "$SUPERVISORPIDFILE" "$READYFILE" "$STOPFILE"

cp "$ROOT/bin/clock-render" /tmp/pcmonitor-clock
chmod 755 /tmp/pcmonitor-clock "$ROOT/bin/pcmonitor-native"

lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null
lipc-set-prop com.lab126.winmgr orientationLock U 2>/dev/null

nohup "$ROOT/bin/monitor-supervisor.sh" "$ORIENTATION" >"$LOGFILE" 2>&1 &
echo $! > "$SUPERVISORPIDFILE"

for WAIT in 1 2 3 4 5 6 7 8; do
    [ -f "$READYFILE" ] && exit 0
    sleep 1
done

touch "$STOPFILE"
[ -f "$PIDFILE" ] && kill "$(cat "$PIDFILE")" 2>/dev/null
[ -f "$SUPERVISORPIDFILE" ] && kill "$(cat "$SUPERVISORPIDFILE")" 2>/dev/null
rm -f "$PIDFILE" "$SUPERVISORPIDFILE" "$READYFILE" /tmp/pcmonitor-native
lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
lipc-set-prop com.lab126.winmgr orientationLock U 2>/dev/null
lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home 2>/dev/null
exit 1
