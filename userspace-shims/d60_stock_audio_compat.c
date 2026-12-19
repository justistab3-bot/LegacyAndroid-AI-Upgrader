#include <stdarg.h>
#include <stdint.h>

extern int __android_log_vprint(int, const char *, const char *, va_list);
extern int __android_log_print(int, const char *, const char *, ...);

struct xlog_record {
    const char *tag;
    const char *format;
    int priority;
};

/* Stock liblog disassembly: record offsets 0=tag, 4=format, 8=priority. */
int __xlog_buf_printf(int buffer, const struct xlog_record *r, ...) {
    (void)buffer;
    if (!r) return -1;
    if (r->priority < 4) return 0; /* Avoid per-PCM-write verbose/debug log traffic. */
    va_list ap;
    va_start(ap, r);
    int n = __android_log_vprint(r->priority, r->tag, r->format, ap);
    va_end(ap);
    return n;
}

int android_atomic_inc(volatile int *p) {
    return __atomic_fetch_add(p, 1, __ATOMIC_SEQ_CST);
}

/* Raw ARM EABI syscall wrapper for access(path, mode) so this shim stays zero DT_NEEDED. */
static int raw_access(const char *path, int mode) {
    register long r0 __asm__("r0") = (long)path;
    register long r1 __asm__("r1") = (long)mode;
    register long r7 __asm__("r7") = 33; /* __NR_access */
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r7) : "memory");
    return (int)r0;
}

/* Check for real D60 factory audio NVRAM calibration copied to /data/nvram. */
int _ZN7android15checkNvramReadyEv(void) {
    static int logged_state = -1;
    int ready = (raw_access("/data/nvram/APCFG/APRDCL/Audio_ver1_Vol_custom", 4 /* R_OK */) == 0) ? 1 : 0;
    if (ready != logged_state) {
        logged_state = ready;
        if (ready) {
            __android_log_print(4, "D60StockAudio", "NVRAM ready (/data/nvram)");
        } else {
            __android_log_print(5, "D60StockAudio", "NVRAM unavailable (/data/nvram missing); use stock defaults");
        }
    }
    return ready;
}

/* Optional MTK voice-unlock extension is absent from Oreo AudioSystem. */
#define UNSUPPORTED(name) \
    int name(void) { \
        __android_log_print(5, "D60StockAudio", "unsupported: " #name); \
        return -38; \
    }

void *_ZN7android11AudioSystem24getVoiceUnlockDLInstanceEv(void) { return 0; }
UNSUPPORTED(_ZN7android11AudioSystem23GetVoiceUnlockDLLatencyEv)
UNSUPPORTED(_ZN7android11AudioSystem17SetVoiceUnlockSRCEjj)
UNSUPPORTED(_ZN7android11AudioSystem18startVoiceUnlockDLEv)
UNSUPPORTED(_ZN7android11AudioSystem15ReadRefFromRingEPvjS1_)
UNSUPPORTED(_ZN7android11AudioSystem20GetVoiceUnlockULTimeEPv)
UNSUPPORTED(_ZN7android11AudioSystem25freeVoiceUnlockDLInstanceEv)
UNSUPPORTED(_ZN7android11AudioSystem17stopVoiceUnlockDLEv)

/* MTK analog-TV binder extension is unavailable; return an empty sp. */
void _ZN7android15IATVCtrlService11asInterfaceERKNS_2spINS_7IBinderEEE(void **result, const void *binder) {
    (void)binder;
    *result = 0;
    __android_log_print(5, "D60StockAudio", "analog TV binder extension unavailable");
}
