#!/sbin/busybox sh
BB=/sbin/busybox
wpa=0
cleanup() {
    if [ "$wpa" -gt 1 ]; then
        kill -TERM "$wpa" 2>/dev/null || true
        wait "$wpa" 2>/dev/null || true
    fi
    /system/bin/setprop init.svc.wpa_supplicant stopped
}
trap 'cleanup; exit 0' INT TERM EXIT
/system/bin/setprop sys.m8.wpa.request stop
/system/bin/setprop init.svc.wpa_supplicant stopped
echo "controller ready pid=$$"
while :; do
    req=$(/system/bin/getprop sys.m8.wpa.request)
    if [ "$wpa" -gt 1 ] && ! kill -0 "$wpa" 2>/dev/null; then
        wait "$wpa"; echo "supplicant exited rc=$?"
        wpa=0
        /system/bin/setprop init.svc.wpa_supplicant stopped
    fi
    if [ "$req" = stop ] && [ "$wpa" -gt 1 ]; then
        kill -TERM "$wpa" 2>/dev/null || true
        wait "$wpa" 2>/dev/null || true
        wpa=0
        /system/bin/setprop init.svc.wpa_supplicant stopped
    elif [ "$req" = start ] && [ "$wpa" -eq 0 ] && [ -d /sys/class/net/wlan0 ]; then
        /system/bin/setprop init.svc.wpa_supplicant starting
        /vendor/bin/hw/wpa_supplicant -iwlan0 -Dnl80211 \
            -c/data/misc/wifi/wpa_supplicant.conf -e/data/misc/wifi/entropy.bin \
            -I/system/etc/wifi/wpa_supplicant_overlay.conf \
            -O/data/misc/wifi/sockets -g/data/misc/wifi/sockets/wpa_wlan0 \
            >> /dev/d60-framework/wpasupplicant-controlled.txt 2>&1 &
        wpa=$!
        $BB sleep 0.2
        if kill -0 "$wpa" 2>/dev/null; then
            /system/bin/setprop init.svc.wpa_supplicant running
            echo "started real STA supplicant pid=$wpa"
        fi
    fi
    $BB sleep 0.2
done
