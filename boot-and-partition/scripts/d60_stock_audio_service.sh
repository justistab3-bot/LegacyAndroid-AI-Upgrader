#!/sbin/busybox sh
# Child mount namespace: only audioserver sees D60 stock primary audio HAL.
set -eu
BB=/sbin/busybox
$BB mount --make-rprivate /
$BB mount --bind /system/d60/stock-audio/audio.primary.mt6582.so /system/lib/hw/audio.primary.mt6582.so
export LD_LIBRARY_PATH=/system/d60/stock-audio:/system/lib:/vendor/lib
export LD_PRELOAD=/system/d60/bin/d60-stock-audio-compat.so:/system/d60/bin/m8-property-guard.so:/system/d60/bin/m8-log-stderr.so
exec /system/bin/audioserver
