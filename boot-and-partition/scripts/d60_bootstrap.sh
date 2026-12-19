#!/sbin/busybox sh
# Permanent cold-boot launcher for D60 Android 8.1 (LineageOS 15.1 + selective CN/EN scanpen).
# Runs from BOOTIMG ramdisk as init service d60-oreo while keeping root ADB alive.
set -eu
umask 0022
BB=/sbin/busybox

$BB mkdir -p /cache/d60-oreo /dev/d60-framework /dev/d60-data-volume
$BB chmod 0755 /cache/d60-oreo /dev/d60-framework /dev/d60-data-volume
if [ -f /cache/d60-oreo/boot.txt ]; then
    $BB mv -f /cache/d60-oreo/boot.txt /cache/d60-oreo/boot.prev.txt 2>/dev/null || true
fi
exec >>/cache/d60-oreo/boot.txt 2>&1
echo "D60 Oreo 8.1 permanent bootstrap start ($( $BB date 2>/dev/null || echo nodate ))"

if [ -e /cache/d60-oreo/DISABLE ]; then
    echo "D60 Oreo disabled via /cache/d60-oreo/DISABLE; root ADB remains active"
    exit 0
fi

# Wait up to 10s for eMMC partition nodes
n=0
while [ "$n" -lt 20 ]; do
    if [ -b /dev/block/mmcblk0p5 ] && [ -b /dev/block/mmcblk0p7 ]; then
        break
    fi
    $BB sleep 0.5
    n=$((n+1))
done
if [ ! -b /dev/block/mmcblk0p5 ] || [ ! -b /dev/block/mmcblk0p7 ]; then
    echo "ERROR: mmcblk0p5 or mmcblk0p7 missing; root ADB remains active"
    exit 1
fi

# Ensure /mnt/system is mounted read-only from mmcblk0p5
if ! $BB grep -q ' /mnt/system ' /proc/mounts; then
    $BB mkdir -p /mnt/system
    $BB mount -t ext4 -o ro /dev/block/mmcblk0p5 /mnt/system
fi

if [ ! -f /mnt/system/d60/scripts/d60-framework-boot.sh ]; then
    echo "ERROR: /mnt/system/d60/scripts/d60-framework-boot.sh not found; root ADB remains active"
    exit 1
fi

# Bind-mount firmware in root namespace so MTK WMT kernel driver finds /system/etc/firmware/WMT_SOC.cfg
[ -e /etc ] || $BB ln -s /system/etc /etc
$BB mkdir -p /system/etc/firmware
if ! $BB grep -q ' /system/etc/firmware ' /proc/mounts; then
    $BB mount --bind /mnt/system/etc/firmware /system/etc/firmware
fi

# Filesystem check on USRDATA (mmcblk0p7) inside temp mount namespace so Oreo linker resolves
e2rc=0
$BB unshare -m $BB sh -c 'set -eu; /sbin/busybox mount --make-rprivate /; /sbin/busybox mount --bind /mnt/system /system; /system/bin/e2fsck -p /dev/block/mmcblk0p7' || e2rc=$?
echo "e2fsck mmcblk0p7 rc=$e2rc"
if [ "$e2rc" -gt 2 ]; then
    echo "ERROR: e2fsck failed with rc=$e2rc; refusing to mount USERDATA, root ADB remains active"
    exit 1
fi

# Mount persistent USRDATA
if ! $BB grep -q ' /dev/d60-data-volume ' /proc/mounts; then
    $BB mount -t ext4 -o noatime,nosuid,nodev /dev/block/mmcblk0p7 /dev/d60-data-volume
fi

marker=$($BB cat /dev/d60-data-volume/.d60-oreo-volume 2>/dev/null || true)
if [ "$marker" = "D60_OREO_8_1_PERM" ]; then
    echo "USERDATA marker verified: D60_OREO_8_1_PERM"
elif [ ! -d /dev/d60-data-volume/system ] && [ ! -d /dev/d60-data-volume/data ]; then
    echo "USERDATA appears freshly wiped; initializing marker D60_OREO_8_1_PERM"
    echo "D60_OREO_8_1_PERM" > /dev/d60-data-volume/.d60-oreo-volume
    $BB sync
else
    echo "USERDATA marker absent and non-empty; preserving USERDATA, root ADB active"
    $BB umount /dev/d60-data-volume 2>/dev/null || true
    exit 1
fi

base=/dev/d60-data-volume
$BB mkdir -p "$base/data" "$base/user"
[ -e "$base/user/0" ] || [ -L "$base/user/0" ] || $BB ln -s ../data "$base/user/0"
$BB chown 1000:1000 "$base/data" "$base/user"
$BB chmod 0771 "$base/data"
$BB chmod 0711 "$base/user"

export M8_FRAMEWORK_HOLD_SECONDS=0
export M8_GRAPHICS_MODE=fbcopy
echo "Launching /mnt/system/d60/scripts/d60-framework-boot.sh (infinite hold)..."
exec $BB unshare -m $BB sh /mnt/system/d60/scripts/d60-framework-boot.sh
