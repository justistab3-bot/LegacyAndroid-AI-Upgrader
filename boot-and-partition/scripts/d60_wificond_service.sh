#!/sbin/busybox sh
BB=/sbin/busybox
child=0
stop() {
    trap '' INT TERM
    if [ "$child" -gt 1 ]; then
        kill -TERM "$child" 2>/dev/null || true
        wait "$child" 2>/dev/null || true
    fi
    exit 0
}
trap stop INT TERM
export LD_PRELOAD=/system/d60/bin/m8-wifi-scan-time.so:/system/d60/bin/m8-property-guard.so:/system/d60/bin/m8-log-stderr.so
while :; do
    /system/bin/wificond &
    child=$!
    echo "wificond started pid=$child"
    wait "$child"
    rc=$?
    child=0
    echo "wificond exited rc=$rc; restart in 2 seconds"
    $BB sleep 2
done
