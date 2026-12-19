#!/sbin/busybox sh
# Restore verified rescue BOOTIMG from /cache before any manual Binder testing.
set -eu
BB=/sbin/busybox
EXPECTED=08e560bace91ba089b011c5ae45f3b3885cfffe8e63df467082828906587d5f2
RESCUE=/cache/d60_rescue_boot.img
NODE_TT=$($BB stat -c '%t:%T' /dev/bootimg)
test "$NODE_TT" = "f0:9"
set -- $($BB sha256sum "$RESCUE")
test "$1" = "$EXPECTED"
$BB dd if="$RESCUE" of=/dev/bootimg bs=1048576 count=6
$BB sync
$BB dd if=/dev/bootimg of=/dev/d60-fallback-verified.img bs=1048576 count=6
set -- $($BB sha256sum /dev/d60-fallback-verified.img)
test "$1" = "$EXPECTED"
echo "$EXPECTED" > /dev/d60-fallback-restored
$BB mkdir -p /cache/d60-v6
echo "$EXPECTED" > /cache/d60-v6/fallback-restored.txt
$BB sync
