#!/sbin/busybox sh
# Permanent Oreo 8.1 framework boot orchestration on D60 (mmcblk0p5 /system + mmcblk0p7 /data).
# All APKs, dictionaries, rotation RRO, keylayout, privapp perms, shims, and seeds live under /system.
set -eu
umask 0022
trap '' HUP
BB=/sbin/busybox
$BB mount --make-rprivate /
$BB mkdir -p /dev/d60-framework /vendor /cache /protect_f /protect_s
$BB mount -o ro /dev/block/mmcblk0p2 /protect_f 2>/dev/null || true
$BB mount -o ro /dev/block/mmcblk0p3 /protect_s 2>/dev/null || true
$BB mount --bind /mnt/system /system
$BB mount --bind /system/vendor /vendor
[ -e /etc ] || $BB ln -s /system/etc /etc

$BB mount -t tmpfs -o mode=0755 tmpfs /mnt
# Make /mnt shared inside this private namespace so vold's /dev/fuse mounts under /mnt/runtime/* propagate into zygote's /storage
$BB mount --make-shared /mnt
$BB mount --bind /dev/d60-data-volume /data
# Keep Android /cache on tmpfs so real mmcblk0p6 (/cache/d60_rescue_boot.img and /cache/d60-oreo/boot.txt) stays untouched
$BB mount -t tmpfs tmpfs /cache
cat <<'EOF' > /dev/d60-test-fstab
/devices/platform/mtk-msdc.1/mmc_host*   auto   auto   defaults   voldmanaged=sdcard1:auto
EOF
$BB touch /fstab.mt6582
$BB mount --bind /dev/d60-test-fstab /fstab.mt6582
$BB mount -t debugfs debugfs /sys/kernel/debug || true

echo "$$" > /dev/d60-framework/owner.pid
$BB chmod 0666 /dev/hwbinder /dev/vndbinder /dev/ion
$BB chown 1000:1003 /dev/ion
echo 1 > /proc/sys/vm/overcommit_memory
for led in /sys/class/leds/lcd-backlight/brightness /sys/class/leds/lcd-backlight/duty; do
    [ -e "$led" ] && $BB chmod 0666 "$led" || true
done
for node in /dev/camera-sysram /dev/camera-isp /dev/camera-pipemgr /dev/kd_camera_hw /dev/kd_camera_flashlight /dev/kd_camera_hw_bus2 /dev/CAM_CAL_DRV /dev/OV5670AF /dev/GC5035AF /proc/driver/camsensor2 /sys/devices/platform/kd_camera_flashlight.0/Flashlight_Ctl /dev/stpbt; do
    [ -e "$node" ] && $BB chmod 0666 "$node" || true
done

for c in plat_service_contexts nonplat_service_contexts plat_hwservice_contexts nonplat_hwservice_contexts vndservice_contexts plat_seapp_contexts nonplat_seapp_contexts; do
    $BB touch /$c
    $BB mount --bind /system/d60/contexts/$c /$c
done
if [ -x /system/d60/bin/d60-load-policy ] && [ -f /system/d60/sepolicy28 ]; then
    /system/d60/bin/d60-load-policy /system/d60/sepolicy28 || echo "policy load failed"
fi
echo 0 > /sys/fs/selinux/enforce 2>/dev/null || true

$BB mkdir -p /storage /storage/self /mnt/media_rw /mnt/runtime/default/self /mnt/runtime/read/self /mnt/runtime/write/self /mnt/runtime/default/emulated /mnt/runtime/read/emulated /mnt/runtime/write/emulated /mnt/user/0 /cache/backup /cache/backup_stage
$BB chmod 0755 /dev/d60-framework /storage /storage/self /mnt/media_rw /mnt/runtime /mnt/user /mnt/user/0
$BB mkdir -p /data/dalvik-cache/arm /data/system /data/system/users/0 /data/user /data/data /data/user_de/0 /data/misc /data/anr /data/local/tmp /data/misc/profiles /data/resource-cache /data/backup /data/backup/pending
$BB mkdir -p /data/misc/user /data/misc/profiles/cur /data/misc/profiles/ref /data/misc_ce/0 /data/misc_de/0 /data/app /data/app-private /data/property /data/system_de/0 /data/system_ce/0
$BB mkdir -p /data/media/0 /data/media/0/iflytek /data/misc/net /data/misc/keystore /data/misc/gatekeeper
$BB chown 1000:1000 /data/data /data/user /data/backup /data/backup/pending /cache/backup /cache/backup_stage
$BB chown 1000:1000 /data/system_ce /data/system_ce/0 /data/system_de /data/system_de/0 /data/misc_ce /data/misc_ce/0 /data/misc_de /data/misc_de/0 /data/user_de /data/user_de/0 /data/resource-cache /data/app /data/app-private
$BB chmod 0771 /data/dalvik-cache /data/dalvik-cache/arm /data/app /data/app-private /data/local /data/local/tmp /data/misc /data/misc_ce /data/misc_ce/0 /data/misc_de /data/misc_de/0 /data/system_ce /data/system_ce/0 /data/system_de /data/system_de/0 /data/user_de /data/user_de/0 /data/resource-cache
$BB chmod 0771 /data/data
$BB chmod 0711 /data/user
$BB chmod 0700 /data/backup /data/backup/pending /cache/backup /cache/backup_stage
[ -e /data/user/0 ] || [ -L /data/user/0 ] || $BB ln -s ../data /data/user/0
$BB chown 1023:1023 /data/media /data/media/0 /data/media/0/iflytek
$BB chmod 0775 /data/media /data/media/0 /data/media/0/iflytek
[ -L /sdcard ] || [ -e /sdcard ] || $BB ln -s /storage/self/primary /sdcard
$BB chown 1000:1000 /data/system /data/system/users /data/system/users/0 /data/anr
$BB chmod 0771 /data/system /data/system/users /data/system/users/0 /data/anr

# Ensure real D60 factory NVRAM calibration and BT_Addr exist BEFORE audioserver starts
if [ -d /system/d60/seed/nvram ] && [ ! -f /data/nvram/APCFG/APRDCL/Audio_ver1_Vol_custom ]; then
    $BB rm -rf /data/nvram
    $BB cp -a /system/d60/seed/nvram /data/nvram 2>/dev/null || true
fi
if [ -d /data/nvram ]; then
    $BB chown -R 1000:1000 /data/nvram 2>/dev/null || true
    $BB chmod -R a+rX /data/nvram 2>/dev/null || true
    for nf in /data/nvram/APCFG/APRDCL/*; do
        [ -f "$nf" ] && $BB chmod 0666 "$nf" || true
    done
fi
if [ -f /system/d60/seed/BT_Addr ] && [ ! -f /data/BT_Addr ]; then
    $BB cp -a /system/d60/seed/BT_Addr /data/BT_Addr 2>/dev/null || true
    $BB chown 0:1000 /data/BT_Addr 2>/dev/null || true
    $BB chmod 0664 /data/BT_Addr 2>/dev/null || true
fi

export ANDROID_ROOT=/system ANDROID_DATA=/data ANDROID_STORAGE=/storage
export ASEC_MOUNTPOINT=/mnt/asec
export EXTERNAL_STORAGE=/sdcard
export PATH=/system/bin:/sbin

/system/bin/setprop ro.boot.hardware mt6582
/system/bin/setprop ro.hardware.sensors sprout
/system/bin/setprop ro.radio.noril 1
for pair in \
    ro.dalvik.vm.native.bridge=0 \
    ro.product.cpu.abilist32=armeabi-v7a,armeabi \
    ro.product.cpu.abilist=armeabi-v7a,armeabi \
    ro.build.version.release=8.1.0 \
    ro.build.version.sdk=27 \
    ro.build.version.preview_sdk=0 \
    ro.build.version.codename=REL \
    ro.build.version.all_codenames=REL \
    persist.sys.dalvik.vm.lib.2=libart.so \
    dalvik.vm.isa.arm.variant=cortex-a7 \
    dalvik.vm.isa.arm.features=default \
    dalvik.vm.heapstartsize=8m \
    dalvik.vm.heapgrowthlimit=128m \
    dalvik.vm.heapsize=256m \
    dalvik.vm.usejit=true \
    ro.sf.lcd_density=160 \
    ro.product.model=D60 \
    ro.hongyao.config=128,128 \
    ro.hongyao.frame=0,0 \
    persist.sys.iflytts_volume=80 \
    persist.sys.is.backscan=yes \
    persist.sys.is.frontscan=no \
    persist.sys.subcamera.mirror=1 \
    persist.sys.key_camera_id=1 \
    ro.custom.backcamera.rotation=180 \
    ro.custom.lefthand_rotation=0 \
    persist.sys.sdcardfs=force_off \
    ro.sys.sdcardfs=false; do
    /system/bin/setprop "${pair%%=*}" "${pair#*=}"
done
/system/bin/setprop dalvik.vm.dex2oat-flags '--runtime-arg -Xnorelocate'
for pair in pm.dexopt.first-boot=quicken pm.dexopt.boot=verify pm.dexopt.install=quicken pm.dexopt.bg-dexopt=speed-profile pm.dexopt.ab-ota=speed-profile pm.dexopt.inactive=verify pm.dexopt.shared=speed; do
    /system/bin/setprop "${pair%%=*}" "${pair#*=}"
done

export LD_PRELOAD=/system/d60/bin/d60-property-guard.so:/system/d60/bin/m8-log-stderr.so
export BOOTCLASSPATH=/system/framework/core-oj.jar:/system/framework/core-libart.jar:/system/framework/conscrypt.jar:/system/framework/okhttp.jar:/system/framework/bouncycastle.jar:/system/framework/apache-xml.jar:/system/framework/legacy-test.jar:/system/framework/ext.jar:/system/framework/framework.jar:/system/framework/telephony-common.jar:/system/framework/voip-common.jar:/system/framework/ims-common.jar:/system/framework/org.apache.http.legacy.boot.jar:/system/framework/android.hidl.base-V1.0-java.jar:/system/framework/android.hidl.manager-V1.0-java.jar
export SYSTEMSERVERCLASSPATH=/system/framework/org.lineageos.platform.jar:/system/framework/org.lineageos.hardware.jar:/system/framework/services.jar:/system/framework/ethernet-service.jar:/system/framework/wifi-service.jar:/system/framework/com.android.location.provider.jar

$BB rm -f /dev/socket/netd /dev/socket/dnsproxyd /dev/socket/mdns /dev/socket/fwmarkd \
          /dev/socket/vold /dev/socket/cryptd /dev/socket/lmkd /dev/socket/zygote \
          /dev/socket/wpa_wlan0 /dev/d60-framework/screen.png /dev/d60-framework/display.txt \
          /dev/d60-framework/services.txt /dev/d60-framework/ready.flag

/system/bin/servicemanager > /dev/d60-framework/sm.txt 2>&1 &
sm=$!
/system/bin/hwservicemanager > /dev/d60-framework/hwsm.txt 2>&1 &
hw=$!
/system/bin/setprop sys.d60.powerctl ""
inst=0;cfg=0;alloc=0;ashmem=0;omx=0;wpa=0;wlanwatch=0;wificond=0;sf=0;bootanim=0;zp=0;health=0;sensors=0;power=0;memtrack=0;netd=0;vold=0;audio=0;wifi=0;bt=0;key=0;gate=0;extractor=0;media=0;lmk=0;cam=0;camprov=0;pw=0
cleanup() {
    for p in "$zp" "$inst" "$netd" "$vold"; do
        [ "$p" -eq 0 ] || /system/d60/bin/m8-zygote-probe cleanup-tree "$p" || true
    done
    for p in "$pw" "$bootanim" "$sf" "$alloc" "$cfg" "$health" "$sensors" "$power" "$memtrack" "$wifi" "$bt" "$audio" "$camprov" "$cam" "$key" "$gate" "$extractor" "$media" "$lmk" "$inst" "$netd" "$vold" "$hw" "$sm" "$ashmem" "$omx" "$wpa" "$wlanwatch" "$wificond"; do
        [ "$p" -eq 0 ] || kill "$p" 2>/dev/null || true
    done
    wait || true
    $BB rm -f /dev/socket/netd /dev/socket/dnsproxyd /dev/socket/mdns /dev/socket/fwmarkd /dev/socket/vold /dev/socket/cryptd /dev/socket/lmkd /dev/socket/zygote
}
trap cleanup INT TERM
$BB sleep 1

# Start display stack + LineageOS bootanimation immediately so animation plays during early boot
/vendor/bin/hw/android.hardware.configstore@1.0-service > /dev/d60-framework/config.txt 2>&1 &
cfg=$!
/vendor/bin/hw/android.hardware.graphics.allocator@2.0-service > /dev/d60-framework/allocator.txt 2>&1 &
alloc=$!
$BB sleep 1
LD_PRELOAD=/system/d60/bin/d60-fbdev-post.so:$LD_PRELOAD /system/bin/surfaceflinger > /dev/d60-framework/surfaceflinger.txt 2>&1 &
sf=$!
sfn=0
while [ "$sfn" -lt 10 ]; do
    if /system/bin/service check SurfaceFlinger 2>/dev/null | $BB grep -q 'found'; then
        break
    fi
    $BB sleep 0.5
    sfn=$((sfn+1))
done
/system/bin/setprop service.bootanim.exit 0
if [ -x /system/bin/bootanimation ]; then
    /system/bin/bootanimation > /dev/d60-framework/bootanim.txt 2>&1 &
    bootanim=$!
fi

/system/bin/hw/android.hidl.allocator@1.0-service > /dev/d60-framework/ashmem-allocator.txt 2>&1 &
ashmem=$!
$BB sleep 1
/system/bin/service check android.hidl.allocator@1.0::IAllocator/ashmem
/vendor/bin/hw/android.hardware.media.omx@1.0-service > /dev/d60-framework/omx.txt 2>&1 &
omx=$!
$BB sleep 1
/system/bin/service check android.hardware.media.omx@1.0::IOmxStore/default
/system/bin/installd > /dev/d60-framework/installd.txt 2>&1 &
inst=$!
$BB sleep 1
/system/bin/service check installd
/system/d60/bin/m8-socket-service lmkd > /dev/d60-framework/lmkd.txt 2>&1 &
lmk=$!
/system/d60/bin/m8-socket-service netd > /dev/d60-framework/netd.txt 2>&1 &
netd=$!
/system/d60/bin/m8-socket-service vold > /dev/d60-framework/vold.txt 2>&1 &
vold=$!
/system/bin/healthd > /dev/d60-framework/healthd.txt 2>&1 &
health=$!
$BB unshare -m $BB sh /system/d60/scripts/d60-stock-audio-service.sh > /dev/d60-framework/audioserver.txt 2>&1 &
audio=$!
/system/bin/keystore /data/misc/keystore > /dev/d60-framework/keystore.txt 2>&1 &
key=$!
/system/bin/gatekeeperd /data/misc/gatekeeper > /dev/d60-framework/gatekeeper.txt 2>&1 &
gate=$!
/system/bin/mediaextractor > /dev/d60-framework/mediaextractor.txt 2>&1 &
extractor=$!
/system/bin/mediaserver > /dev/d60-framework/mediaserver.txt 2>&1 &
media=$!
$BB unshare -m $BB sh /system/d60/scripts/d60-camera-service.sh > /dev/d60-framework/cameraprovider.txt 2>&1 &
camprov=$!
$BB sleep 2
# Run cameraserver as UID 1047 (cameraserver) / GID 1006 (camera) so initializeShimMetadata trusts itself
$BB chpst -u 1047:1006 /system/bin/cameraserver > /dev/d60-framework/cameraserver.txt 2>&1 &
cam=$!
/vendor/bin/hw/android.hardware.sensors@1.0-service > /dev/d60-framework/sensors.txt 2>&1 &
sensors=$!
/vendor/bin/hw/android.hardware.power@1.0-service > /dev/d60-framework/power.txt 2>&1 &
power=$!
/vendor/bin/hw/android.hardware.memtrack@1.0-service > /dev/d60-framework/memtrack.txt 2>&1 &
memtrack=$!

# One-shot MTK WMT/CONSYS Wi-Fi + BT bring-up
$BB mkdir -p /data/misc/wifi/sockets /data/vendor/wifi/wpa/sockets
{
    if [ ! -f /dev/d60-wmt-initialized ]; then
        /system/bin/wmt_loader
        $BB touch /dev/d60-wmt-initialized
        $BB sleep 2
    fi
    if ! $BB pidof 6620_launcher >/dev/null; then
        /system/bin/6620_launcher -p /system/etc/firmware/ &
        $BB sleep 8
    fi
    if [ ! -d /sys/class/net/wlan0 ]; then
        echo 1 > /dev/wmtWifi
        $BB sleep 6
    fi
} > /dev/d60-framework/wifi-bringup.txt 2>&1 || true
$BB ls /sys/class/net > /dev/d60-framework/wifi-net.txt 2>&1 || true
if [ -d /sys/class/net/wlan0 ]; then
    /system/bin/setprop wlan.driver.status ok
fi
if $BB pidof 6620_launcher >/dev/null; then
    /system/bin/setprop service.nvram_init Ready
    /system/bin/setprop persist.mtk.wcn.combo.chipid 0x6582
    LD_PRELOAD=/system/d60/bin/d60-bt-compat.so:$LD_PRELOAD /vendor/bin/hw/android.hardware.bluetooth@1.0-service > /dev/d60-framework/bluetooth.txt 2>&1 &
    bt=$!
fi

# Clean poweroff/reboot watcher (remounts /data read-only after sync)
(
    while :; do
        val=$(/system/bin/getprop sys.d60.powerctl)
        case "$val" in
            shutdown*)
                /system/bin/setprop sys.d60.powerctl ""
                $BB sync
                $BB mount -o remount,ro /data 2>/dev/null || true
                $BB sync
                $BB poweroff -f
                ;;
            reboot*)
                /system/bin/setprop sys.d60.powerctl ""
                $BB sync
                $BB mount -o remount,ro /data 2>/dev/null || true
                $BB sync
                $BB reboot -f
                ;;
        esac
        $BB sleep 1
    done
) &
pw=$!

(
    last=$(/system/bin/getprop wlan.driver.status)
    while :; do
        st=$(/system/bin/getprop wlan.driver.status)
        if [ "$st" != "$last" ]; then
            case "$st" in
                ok)
                    if [ ! -d /sys/class/net/wlan0 ]; then
                        echo 1 > /dev/wmtWifi 2>/dev/null
                        echo "ON $st" >> /dev/d60-framework/wlan-status.txt
                    fi ;;
                unloaded) echo "SKIP-POWERDOWN $st" >> /dev/d60-framework/wlan-status.txt ;;
            esac
            last="$st"
        fi
        $BB sleep 1
    done
) &
wlanwatch=$!

[ -f /data/misc/wifi/wpa_supplicant.conf ] || \
    printf 'ctrl_interface=/data/misc/wifi/sockets\nupdate_config=1\n' > /data/misc/wifi/wpa_supplicant.conf
[ -f /data/misc/wifi/entropy.bin ] || $BB touch /data/misc/wifi/entropy.bin
$BB chown -R 1010:1010 /data/misc/wifi 2>/dev/null || true
$BB chmod 0750 /data/misc/wifi /data/misc/wifi/sockets 2>/dev/null || true
$BB chmod 0640 /data/misc/wifi/wpa_supplicant.conf 2>/dev/null || true
$BB sh /system/d60/scripts/d60-wifi-service-controller.sh > /dev/d60-framework/wifi-controller.txt 2>&1 &
wpa=$!
/system/bin/setprop init.svc.hostapd stopped
$BB sleep 1
$BB sh /system/d60/scripts/d60-wificond-service.sh > /dev/d60-framework/wificond.txt 2>&1 &
wificond=$!
$BB sleep 1
/vendor/bin/hw/android.hardware.wifi@1.0-service > /dev/d60-framework/wifi.txt 2>&1 &
wifi=$!
export M8_LOG_FILE=/dev/d60-framework/systemserver-android.txt
export M8_FRAMEWORK_HOLD_SECONDS=0
$BB touch "$M8_LOG_FILE"
$BB truncate -s 0 "$M8_LOG_FILE"
$BB chmod 0666 "$M8_LOG_FILE"
/system/d60/bin/m8-zygote-probe server > /dev/d60-framework/systemserver.txt 2>&1 &
zp=$!

# Post-boot one-time defaults & idempotent seed recovery from /system/d60/seed/
(
    n=0
    while [ "$n" -lt 80 ]; do
        if /system/bin/settings get system screen_off_timeout >/dev/null 2>&1; then
            if [ ! -f /data/system/.d60_firstboot_done ]; then
                /system/bin/settings put system screen_off_timeout 1800000
                /system/bin/settings put system accelerometer_rotation 0
                /system/bin/settings put system user_rotation 0
                /system/bin/settings put global device_provisioned 1
                /system/bin/settings put secure user_setup_complete 1
                /system/bin/settings put secure immersive_mode_confirmations confirmed
                /system/bin/sh /system/bin/pm disable-user --user 0 org.lineageos.setupwizard >/dev/null 2>&1 || true
                /system/bin/cmd package set-home-activity org.lineageos.trebuchet/com.android.launcher3.searchlauncher.SearchLauncher >/dev/null 2>&1 || true
                /system/bin/settings put global captive_portal_https_url https://connect.rom.miui.com/generate_204
                /system/bin/settings put global captive_portal_http_url http://connect.rom.miui.com/generate_204
                for pkg in com.dosmono.sdk1 com.jxw.zncd com.jxw.launcher; do
                    for perm in android.permission.CAMERA android.permission.RECORD_AUDIO android.permission.READ_EXTERNAL_STORAGE android.permission.WRITE_EXTERNAL_STORAGE android.permission.READ_PHONE_STATE; do
                        /system/bin/sh /system/bin/pm grant "$pkg" "$perm" >/dev/null 2>&1 || true
                    done
                done
                $BB touch /data/system/.d60_firstboot_done
            fi
            /system/bin/settings get system screen_off_timeout >> /dev/d60-framework/screen-timeout.txt 2>&1
            # Idempotent offline license & pref seeds (never overwrite user changes except broken customIsbn)
            if [ -d /system/d60/seed/msc ] && [ ! -e /data/media/0/msc ]; then
                $BB cp -a /system/d60/seed/msc /data/media/0/msc 2>/dev/null || true
                $BB chown -R 1023:1023 /data/media/0/msc 2>/dev/null || true
            fi
            $BB mkdir -p /data/media/0/iflytek
            $BB chown 1023:1023 /data/media/0/iflytek 2>/dev/null || true
            $BB chmod 0775 /data/media/0/iflytek 2>/dev/null || true
            if [ -f /system/d60/seed/604041b8cf55de4ddc7a1220817d7c0cdbb1fd90.xml ] && [ -d /data/data/com.dosmono.sdk1 ]; then
                $BB mkdir -p /data/data/com.dosmono.sdk1/shared_prefs
                if [ ! -f /data/data/com.dosmono.sdk1/shared_prefs/604041b8cf55de4ddc7a1220817d7c0cdbb1fd90.xml ]; then
                    $BB cp /system/d60/seed/604041b8cf55de4ddc7a1220817d7c0cdbb1fd90.xml /data/data/com.dosmono.sdk1/shared_prefs/
                    $BB chown -R 1000:1000 /data/data/com.dosmono.sdk1/shared_prefs
                    $BB chmod 0771 /data/data/com.dosmono.sdk1/shared_prefs
                    $BB chmod 0660 /data/data/com.dosmono.sdk1/shared_prefs/604041b8cf55de4ddc7a1220817d7c0cdbb1fd90.xml
                fi
            fi
            if [ -f /system/d60/seed/preference.xml ] && [ -d /data/data/com.jxw.launcher ]; then
                $BB mkdir -p /data/data/com.jxw.launcher/shared_prefs
                if [ ! -f /data/data/com.jxw.launcher/shared_prefs/preference.xml ] || ! $BB grep -q 'pp39sdb4ghwlxf' /data/data/com.jxw.launcher/shared_prefs/preference.xml 2>/dev/null; then
                    $BB cp /system/d60/seed/preference.xml /data/data/com.jxw.launcher/shared_prefs/preference.xml
                    $BB chown -R 1000:1000 /data/data/com.jxw.launcher/shared_prefs
                    $BB chmod 0771 /data/data/com.jxw.launcher/shared_prefs
                    $BB chmod 0660 /data/data/com.jxw.launcher/shared_prefs/preference.xml
                fi
            fi
            if [ -d /system/d60/seed/zncd_shared_prefs ] && [ -d /data/data/com.jxw.zncd ]; then
                zuid=$($BB stat -c '%u' /data/data/com.jxw.zncd 2>/dev/null || echo "")
                if [ -n "$zuid" ]; then
                    $BB mkdir -p /data/data/com.jxw.zncd/shared_prefs
                    for xf in /system/d60/seed/zncd_shared_prefs/*.xml; do
                        [ -f "$xf" ] || continue
                        bn=$($BB basename "$xf")
                        if [ ! -f "/data/data/com.jxw.zncd/shared_prefs/$bn" ]; then
                            $BB cp "$xf" "/data/data/com.jxw.zncd/shared_prefs/$bn"
                        fi
                    done
                    $BB chown -R "$zuid:$zuid" /data/data/com.jxw.zncd/shared_prefs
                    $BB chmod 0771 /data/data/com.jxw.zncd/shared_prefs
                    $BB chmod 0660 /data/data/com.jxw.zncd/shared_prefs/*.xml 2>/dev/null || true
                fi
            fi
            if [ -d /data/data/com.android.camera2 ]; then
                cuid=$($BB stat -c '%u' /data/data/com.android.camera2 2>/dev/null || echo "")
                if [ -n "$cuid" ]; then
                    $BB mkdir -p /data/data/com.android.camera2/shared_prefs
                    for mod in PhotoModule VideoModule; do
                        pf="/data/data/com.android.camera2/shared_prefs/com.android.camera2_preferences_camera_${mod}.xml"
                        if [ ! -f "$pf" ]; then
                            printf "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n    <string name=\"pref_camera_id_key\">1</string>\n</map>\n" > "$pf"
                        fi
                    done
                    $BB chown -R "$cuid:$cuid" /data/data/com.android.camera2/shared_prefs
                    $BB chmod 0771 /data/data/com.android.camera2/shared_prefs
                    $BB chmod 0660 /data/data/com.android.camera2/shared_prefs/*.xml 2>/dev/null || true
                fi
            fi
            # Wait up to 60s for vold's FUSE mount / boot_completed, then expose /storage/emulated and fix /data/media/0 perms for UID 1023 sdcard daemon
            w=0
            while [ "$w" -lt 20 ]; do
                if [ "$(/system/bin/getprop sys.boot_completed)" = "1" ] && [ -d /mnt/runtime/write/emulated/0 ]; then
                    break
                fi
                $BB sleep 3
                w=$((w+1))
            done
            /system/bin/setprop service.bootanim.exit 1
            $BB mkdir -p /data/media/0/iflytek /data/media/0/DCIM/Camera /data/media/0/Pictures /data/media/0/Download
            $BB chown -R 1023:1023 /data/media/0 2>/dev/null || true
            $BB chmod 0775 /data/media /data/media/0 2>/dev/null || true
            $BB find /data/media/0 -type d -exec $BB chmod 0775 {} \; 2>/dev/null || true
            if [ -d /mnt/runtime/write/emulated/0 ] && [ ! -d /storage/emulated/0/iflytek ]; then
                $BB mkdir -p /storage/emulated
                $BB mount --bind /mnt/runtime/write/emulated /storage/emulated 2>/dev/null || true
            fi
            [ -e /storage/self/primary ] || [ -L /storage/self/primary ] || $BB ln -s /storage/emulated/0 /storage/self/primary
            echo "POSTBOOT_DONE" > /dev/d60-framework/postboot.flag
            break
        fi
        n=$((n+1))
        $BB sleep 3
    done
) &

$BB sleep 55
$BB timeout 6 /system/bin/input keyevent 224 >/dev/null 2>&1 || true
$BB sleep 2
$BB timeout 6 /system/bin/service list > /dev/d60-framework/services.txt 2>&1 || true
$BB timeout 6 /system/bin/dumpsys display > /dev/d60-framework/display.txt 2>&1 || true
$BB timeout 6 /system/bin/screencap -p /dev/d60-framework/screen.png > /dev/d60-framework/screencap.txt 2>&1 || true
echo "READY" > /dev/d60-framework/ready.flag
wait "$zp" || echo "systemserver_probe_rc=$?"
