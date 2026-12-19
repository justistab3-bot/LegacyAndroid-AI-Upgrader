/* Bounded Oreo framework property guard for D60:
 * - Preserves Android 5 31-char property aliases for Lineage settings counters.
 * - Retains legacy property area across SELinux context switch.
 * - Routes ctl.{start,stop} wpa_supplicant to sys.m8.wpa.request.
 * - Forwards sys.powerctl to sys.d60.powerctl so shutdown/reboot dialogs do not hang.
 * - Keeps USB/adb root properties protected from framework override. */
extern int strcmp(const char *, const char *);
extern int strncmp(const char *, const char *, __SIZE_TYPE__);
extern void *dlsym(void *, const char *);
extern int __android_log_print(int, const char *, const char *, ...);
extern int *__errno(void);
extern unsigned getuid(void);
extern int access(const char *, int);
extern void *__system_property_area__;

static const char *legacy_name(const char *key) {
    if (!strcmp(key, "sys.lineage_settings_system_version")) return "sys.settings_m8_lineage_system";
    if (!strcmp(key, "sys.lineage_settings_secure_version")) return "sys.settings_m8_lineage_secure";
    if (!strcmp(key, "sys.lineage_settings_global_version")) return "sys.settings_m8_lineage_global";
    return key;
}

void *__system_property_find(const char *key) {
    static void *(*next)(const char *);
    if (!next) next = dlsym((void *)-2, "__system_property_find");
    return next ? next(legacy_name(key)) : (void *)0;
}

int __system_property_get(const char *key, char *value) {
    if (!strcmp(key, "persist.mtk.wcn.combo.chipid")) {
        static const char v[] = "0x6582";
        for (int i = 0; i < (int)sizeof(v); i++) value[i] = v[i];
        return (int)sizeof(v) - 1;
    }
    static int (*next)(const char *, char *);
    if (!next) next = dlsym((void *)-2, "__system_property_get");
    return next ? next(legacy_name(key), value) : 0;
}

int __system_properties_init(void) {
    int saved = *__errno();
    if (__system_property_area__ &&
        access("/dev/__properties__/properties_serial", 0) != 0 &&
        *__errno() == 20) {
        __android_log_print(4, "D60Property", "retaining legacy property area across context switch uid=%u", getuid());
        *__errno() = saved;
        return 0;
    }
    int (*next)(void) = dlsym((void *)-2, "__system_properties_init");
    return next ? next() : -1;
}

static int request_supplicant(const char *request) {
    static int (*next)(const char *, const char *);
    if (!next) next = dlsym((void *)-2, "__system_property_set");
    return next ? next("sys.m8.wpa.request", request) : -1;
}

int __system_property_set(const char *key, const char *value) {
    static int (*next)(const char *, const char *);
    if (!next) next = dlsym((void *)-2, "__system_property_set");
    if (!strncmp(key, "ctl.", 4)) {
        if (!strcmp(value, "wpa_supplicant") && (!strcmp(key, "ctl.start") || !strcmp(key, "ctl.stop"))) {
            int rc = request_supplicant(!strcmp(key, "ctl.start") ? "start" : "stop");
            __android_log_print(4, "D60Guard", "supplicant controller request %s rc=%d", key, rc);
            return rc;
        }
        __android_log_print(5, "D60Guard", "diagnostic init request ignored: %s=%s", key, value);
        return 0;
    }
    if (!strcmp(key, "sys.powerctl")) {
        int rc = next ? next("sys.d60.powerctl", value) : -1;
        __android_log_print(4, "D60Guard", "forwarded sys.powerctl=%s -> sys.d60.powerctl rc=%d", value, rc);
        return 0;
    }
    if (!strcmp(key, "sys.usb.config") ||
        !strcmp(key, "persist.sys.usb.config") ||
        !strcmp(key, "service.adb.root")) {
        __android_log_print(5, "D60Guard", "blocked %s=%s", key, value);
        return -1;
    }
    return next ? next(legacy_name(key), value) : -1;
}
