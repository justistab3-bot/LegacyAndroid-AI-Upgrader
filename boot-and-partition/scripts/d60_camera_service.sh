#!/sbin/busybox sh
# Child mount namespace: only camera.provider@2.4-service sees D60 stock Camera HAL1 stack.
set -eu
BB=/sbin/busybox
$BB mount --make-rprivate /
$BB mount --bind /system/d60/stock-cam/camera.mt6582.so /system/lib/hw/camera.mt6582.so
if [ -f /vendor/lib/hw/camera.mt6582.so ]; then
    $BB mount --bind /system/d60/stock-cam/camera.mt6582.so /vendor/lib/hw/camera.mt6582.so
fi
export LD_LIBRARY_PATH=/system/d60/stock-cam:/system/lib:/vendor/lib
export LD_PRELOAD=/system/d60/bin/d60-camera-compat.so:/system/d60/bin/d60-property-guard.so:/system/d60/bin/m8-log-stderr.so
exec /vendor/bin/hw/android.hardware.camera.provider@2.4-service
