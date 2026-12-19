/* Narrow compat shim for running D60 stock Android 5 Camera HAL1 (42 isolated libs)
 * inside android.hardware.camera.provider@2.4-service's child mount namespace on Oreo 8.1.
 * Resolves libui.so symbols lazily using RTLD_NOW (2) so LD_PRELOAD never fails at startup. */
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <signal.h>

extern int __android_log_vprint(int, const char *, const char *, va_list);
extern int __android_log_print(int, const char *, const char *, ...);
extern void *dlopen(const char *, int);
extern void *dlsym(void *, const char *);
extern const char *dlerror(void);
typedef struct {
    const char *dli_fname;
    void *dli_fbase;
    const char *dli_sname;
    void *dli_saddr;
} d60_dl_info_t;
extern int dladdr(const void *addr, d60_dl_info_t *info);

/* Exact ARM32 Linux kernel rt_sigaction ABI (avoids Bionic vs musl struct sigaction mismatch). */
struct d60_k_sigaction {
    void (*handler)(int, siginfo_t *, void *);
    unsigned long flags;
    void (*restorer)(void);
    uint32_t mask[2];
};

static void d60_log_sym(const char *label, uintptr_t addr) {
    d60_dl_info_t info;
    info.dli_fname = 0; info.dli_fbase = 0; info.dli_sname = 0; info.dli_saddr = 0;
    if (addr && dladdr((const void *)addr, &info) && info.dli_fname) {
        __android_log_print(6, "D60CamCompat",
            "SIGSEGV %s=0x%08x %s+0x%x (%s)",
            label, (unsigned)addr, info.dli_fname,
            (unsigned)(addr - (uintptr_t)info.dli_fbase),
            info.dli_sname ? info.dli_sname : "?");
    } else {
        __android_log_print(6, "D60CamCompat", "SIGSEGV %s=0x%08x (no dladdr)", label, (unsigned)addr);
    }
}

static void d60_segv_handler(int sig, siginfo_t *si, void *uctx) {
    (void)sig;
    uintptr_t fault = si ? (uintptr_t)si->si_addr : 0;
    const ucontext_t *uc = (const ucontext_t *)uctx;
    uintptr_t pc = uc ? (uintptr_t)uc->uc_mcontext.arm_pc : 0;
    uintptr_t lr = uc ? (uintptr_t)uc->uc_mcontext.arm_lr : 0;
    uintptr_t sp = uc ? (uintptr_t)uc->uc_mcontext.arm_sp : 0;
    unsigned r0 = uc ? (unsigned)uc->uc_mcontext.arm_r0 : 0;
    unsigned r1 = uc ? (unsigned)uc->uc_mcontext.arm_r1 : 0;
    unsigned r2 = uc ? (unsigned)uc->uc_mcontext.arm_r2 : 0;
    unsigned r3 = uc ? (unsigned)uc->uc_mcontext.arm_r3 : 0;
    __android_log_print(6, "D60CamCompat",
        "SIGSEGV fault=0x%08x sp=0x%08x r0=0x%08x r1=0x%08x r2=0x%08x r3=0x%08x",
        (unsigned)fault, (unsigned)sp, r0, r1, r2, r3);
    d60_log_sym("pc", pc);
    d60_log_sym("lr", lr);
}

__attribute__((constructor))
static void d60_install_segv_handler(void) {
    /* Kernel ARM32 rt_sigaction syscall = 174; SA_SIGINFO=4, SA_RESETHAND=0x80000000. */
    struct d60_k_sigaction sa;
    sa.handler = d60_segv_handler;
    sa.flags = 0x80000004u;
    sa.restorer = 0;
    sa.mask[0] = 0;
    sa.mask[1] = 0;
    register long r7 __asm__("r7") = 174;
    register long r0 __asm__("r0") = 11;
    register long r1 __asm__("r1") = (long)&sa;
    register long r2 __asm__("r2") = 0;
    register long r3 __asm__("r3") = 8;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r7) : "memory");
    __android_log_print(4, "D60CamCompat", "installed SIGSEGV handler rc=%ld", r0);
}

static void *resolve_ui(const char *sym) {
    static void *libui = 0;
    if (!libui) {
        /* Bionic32: RTLD_NOW = 2. Never pass 0x100 (invalid flags on Bionic32). */
        libui = dlopen("libui.so", 2);
        if (!libui) libui = dlopen("/system/lib/libui.so", 2);
        if (!libui) {
            __android_log_print(6, "D60CamCompat", "dlopen(libui.so) failed: %s", dlerror());
            return 0;
        }
    }
    void *fn = dlsym(libui, sym);
    if (!fn) __android_log_print(6, "D60CamCompat", "dlsym(%s) failed: %s", sym, dlerror());
    return fn;
}

/* 1. Stock xlog -> Android log (tag@0, fmt@4, prio@8). */
struct xlog_record { const char *tag; const char *format; int priority; };
int __xlog_buf_printf(int buffer, const struct xlog_record *r, ...) {
    (void)buffer;
    if (!r) return -1;
    if (r->priority < 5) return 0;
    va_list ap;
    va_start(ap, r);
    int n = __android_log_vprint(r->priority, r->tag, r->format, ap);
    va_end(ap);
    return n;
}

/* 2. Legacy android_atomic_* helpers removed from Oreo libcutils. */
int32_t android_atomic_acquire_load(volatile const int32_t *addr) {
    return __atomic_load_n(addr, __ATOMIC_ACQUIRE);
}
int32_t android_atomic_release_load(volatile const int32_t *addr) {
    return __atomic_load_n(addr, __ATOMIC_SEQ_CST);
}
void android_atomic_release_store(int32_t value, volatile int32_t *addr) {
    __atomic_store_n(addr, value, __ATOMIC_RELEASE);
}
int32_t android_atomic_inc(volatile int32_t *addr) {
    return __atomic_fetch_add(addr, 1, __ATOMIC_SEQ_CST);
}
int32_t android_atomic_dec(volatile int32_t *addr) {
    return __atomic_fetch_sub(addr, 1, __ATOMIC_SEQ_CST);
}
int32_t android_atomic_and(int32_t value, volatile int32_t *addr) {
    return __atomic_fetch_and(addr, value, __ATOMIC_SEQ_CST);
}
int32_t android_atomic_or(int32_t value, volatile int32_t *addr) {
    return __atomic_fetch_or(addr, value, __ATOMIC_SEQ_CST);
}

/* 3. GraphicBuffer constructors (Android 5 -> Oreo libui.so, verified 0x88 size in M8). */
void *_ZN7android13GraphicBufferC1Ejjij(void *self, uint32_t w, uint32_t h, int format, uint32_t usage) {
    static void *(*gb_default)(void *) = 0;
    static int (*gb_realloc)(void *, uint32_t, uint32_t, int, uint32_t, uint64_t) = 0;
    if (!gb_default) gb_default = resolve_ui("_ZN7android13GraphicBufferC1Ev");
    if (!gb_realloc) gb_realloc = resolve_ui("_ZN7android13GraphicBuffer10reallocateEjjijy");
    if (!gb_default || !gb_realloc) return self;
    gb_default(self);
    int rc = gb_realloc(self, w, h, format, 1, (uint64_t)usage);
    *(int *)((unsigned char *)self + 0x70) = rc;
    if (rc)
        __android_log_print(6, "D60CamCompat", "GraphicBuffer realloc failed %ux%u fmt=%d rc=%d", w, h, format, rc);
    return self;
}

void *_ZN7android13GraphicBufferC1EjjijjP13native_handleb(
    void *self, uint32_t w, uint32_t h, int format, uint32_t usage,
    uint32_t stride, void *handle, _Bool owner) {
    static void *(*gb_wrap)(void *, uint32_t, uint32_t, int, uint32_t, uint32_t, uint32_t, void *, _Bool) = 0;
    if (!gb_wrap) gb_wrap = resolve_ui("_ZN7android13GraphicBufferC1EjjijjjP13native_handleb");
    if (!gb_wrap) return self;
    return gb_wrap(self, w, h, format, 1, usage, stride, handle, owner);
}

/* 4. GraphicBufferMapper int->uint32_t usage forwarding into Oreo libui.so. */
int _ZN7android19GraphicBufferMapper4lockEPK13native_handleiRKNS_4RectEPPv(
    void *self, const void *handle, int usage, const void *rect, void **vaddr) {
    static int (*fn)(void *, const void *, uint32_t, const void *, void **) = 0;
    static int logged = 0;
    if (!fn) fn = resolve_ui("_ZN7android19GraphicBufferMapper4lockEPK13native_handlejRKNS_4RectEPPv");
    if (!fn) return -38;
    if (logged < 2) {
        __android_log_print(4, "D60CamCompat",
            "GBM::lock pre #%d self=%p handle=%p usage=0x%x rect=%p vaddr=%p",
            logged, self, handle, (unsigned)usage, rect, vaddr);
    }
    int rc = fn(self, handle, (uint32_t)usage, rect, vaddr);
    if (logged < 2) {
        __android_log_print(4, "D60CamCompat",
            "GBM::lock post #%d rc=%d *vaddr=%p",
            logged, rc, vaddr ? *vaddr : 0);
        logged++;
    }
    return rc;
}

int _ZN7android19GraphicBufferMapper9lockYCbCrEPK13native_handleiRKNS_4RectEP13android_ycbcr(
    void *self, const void *handle, int usage, const void *rect, void *ycbcr) {
    static int (*fn)(void *, const void *, uint32_t, const void *, void *) = 0;
    if (!fn) fn = resolve_ui("_ZN7android19GraphicBufferMapper9lockYCbCrEPK13native_handlejRKNS_4RectEP13android_ycbcr");
    if (!fn) return -38;
    return fn(self, handle, (uint32_t)usage, rect, ycbcr);
}

/* 5. SensorManager / SensorEventQueue stubs used only by libcam.utils.sensorlistener.so. */
int _ZN7android9SingletonINS_13SensorManagerEE5sLockE[4] = {0};
void *_ZN7android9SingletonINS_13SensorManagerEE9sInstanceE = 0;
void *_ZN7android13SensorManagerC1Ev(void *self) { return self; }
void *_ZN7android13SensorManager16getDefaultSensorEi(void *self, int type) {
    (void)self; (void)type; return 0;
}
void _ZN7android13SensorManager16createEventQueueEv(void **ret_sp, void *self) {
    (void)self; if (ret_sp) *ret_sp = 0;
}
int _ZN7android16SensorEventQueue4readEP12ASensorEventj(void *self, void *events, uint32_t count) {
    (void)self; (void)events; (void)count; return 0;
}
int _ZNK7android16SensorEventQueue12enableSensorEPKNS_6SensorE(const void *self, const void *sensor) {
    (void)self; (void)sensor; return -38;
}
int _ZNK7android16SensorEventQueue13disableSensorEPKNS_6SensorE(const void *self, const void *sensor) {
    (void)self; (void)sensor; return -38;
}
int _ZNK7android16SensorEventQueue12setEventRateEPKNS_6SensorEx(const void *self, const void *sensor, int64_t ns) {
    (void)self; (void)sensor; (void)ns; return -38;
}
int _ZNK7android16SensorEventQueue5getFdEv(const void *self) {
    (void)self; return -1;
}

/* 6. Fast-fail NvramDrv::readNvramData when Android 5 nvram_daemon is absent.
 *    Returns exact stock NVRAM_ERROR (0x80000003) instead of spinning 10s per call,
 *    so callers fall back immediately to stock readDefaultData(). */
int _ZN8NvramDrv13readNvramDataE30CAMERA_DUAL_CAMERA_SENSOR_ENUM21CAMERA_DATA_TYPE_ENUMPv(
    void *self, int sensorDev, int dataType, void *pData) {
    (void)self; (void)sensorDev; (void)dataType; (void)pData;
    static int logged;
    if (logged < 3) {
        logged++;
        __android_log_print(5, "D60CamCompat", "NvramDrv unavailable; returning 0x80000003 for defaults");
    }
    return (int)0x80000003;
}

struct d60_camera_memory {
    void *data;
    size_t size;
    void *handle;
    void (*release)(struct d60_camera_memory *mem);
};

static void d60_copy_bytes(void *dst, const void *src, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    if ((((uintptr_t)d | (uintptr_t)s) & 3u) == 0u) {
        uint32_t *dw = (uint32_t *)d;
        const uint32_t *sw = (const uint32_t *)s;
        while (n >= 4u) {
            *dw++ = *sw++;
            n -= 4u;
        }
        d = (unsigned char *)dw;
        s = (const unsigned char *)sw;
    }
    while (n--) *d++ = *s++;
}

/* 7. Supply missing `user` cookie when MTK libcam.client.so drops arg4 in mRequestMemory.
 *    Interposes Cam1DeviceBase::setCallbacks via a 4-slot static trampoline table. */
typedef void (*cam_notify_cb)(int32_t msg_type, int32_t ext1, int32_t ext2, void *user);
typedef void (*cam_data_cb)(int32_t msg_type, const void *data, unsigned int index, void *metadata, void *user);
typedef void (*cam_data_ts_cb)(int64_t timestamp, int32_t msg_type, const void *data, unsigned int index, void *user);
typedef void *(*cam_get_mem_cb)(int fd, size_t buf_size, unsigned int num_bufs, void *user);
typedef void (*cam_set_callbacks_fn)(
    void *self, cam_notify_cb notify, cam_data_cb data,
    cam_data_ts_cb data_ts, cam_get_mem_cb get_mem, void *user);

static struct {
    void *self;
    void *user;
    cam_notify_cb notify;
    cam_data_cb data;
    cam_data_ts_cb data_ts;
    cam_get_mem_cb get_mem;
    int logged;
} g_cb_slots[4];

static unsigned g_cb_next;

#define DEFINE_CB_TRAMPS(N) \
    static void tramp_notify_##N(int32_t m, int32_t e1, int32_t e2, void *u) { \
        if (!g_cb_slots[N].notify) return; \
        void *cookie = u ? u : g_cb_slots[N].user; \
        if (m == 0x40000000 && e1 == 0x11) { \
            __android_log_print(4, "D60CamCompat", "translated MTK ext shutter -> CAMERA_MSG_SHUTTER (slot=%d e2=%d)", N, e2); \
            g_cb_slots[N].notify(0x0002, 0, 0, cookie); \
            return; \
        } \
        g_cb_slots[N].notify(m, e1, e2, cookie); \
    } \
    static void tramp_data_##N(int32_t m, const void *d, unsigned int idx, void *meta, void *u) { \
        if (!g_cb_slots[N].data) return; \
        void *cookie = u ? u : g_cb_slots[N].user; \
        if (m == (int32_t)0x80000000u && d != 0) { \
            const struct d60_camera_memory *cm = (const struct d60_camera_memory *)d; \
            if (cm->data && cm->size > 10u) { \
                const unsigned char *bytes = (const unsigned char *)cm->data; \
                if (bytes[8] == 0xffu && bytes[9] == 0xd8u && g_cb_slots[N].get_mem) { \
                    size_t jpg_sz = cm->size - 8u; \
                    unsigned ext_type = (unsigned)bytes[0] | ((unsigned)bytes[1] << 8) | \
                        ((unsigned)bytes[2] << 16) | ((unsigned)bytes[3] << 24); \
                    struct d60_camera_memory *new_mem = \
                        (struct d60_camera_memory *)g_cb_slots[N].get_mem(-1, jpg_sz, 1, cookie); \
                    if (new_mem && new_mem->data) { \
                        d60_copy_bytes(new_mem->data, bytes + 8u, jpg_sz); \
                        __android_log_print(4, "D60CamCompat", \
                            "translated MTK ext JPEG slot=%d ext_type=%u raw_sz=%u -> jpg_sz=%u", \
                            N, ext_type, (unsigned)cm->size, (unsigned)jpg_sz); \
                        g_cb_slots[N].data(0x0100, new_mem, 0, meta, cookie); \
                        if (new_mem->release) new_mem->release(new_mem); \
                        return; \
                    } else { \
                        __android_log_print(6, "D60CamCompat", \
                            "get_mem failed for translated JPEG jpg_sz=%u", (unsigned)jpg_sz); \
                        if (new_mem && new_mem->release) new_mem->release(new_mem); \
                    } \
                } \
            } \
        } \
        g_cb_slots[N].data(m, d, idx, meta, cookie); \
    } \
    static void tramp_data_ts_##N(int64_t ts, int32_t m, const void *d, unsigned int idx, void *u) { \
        if (g_cb_slots[N].data_ts) g_cb_slots[N].data_ts(ts, m, d, idx, u ? u : g_cb_slots[N].user); \
    } \
    static void *tramp_get_mem_##N(int fd, size_t sz, unsigned int cnt, void *u) { \
        if (!g_cb_slots[N].get_mem) return 0; \
        void *cookie = u ? u : g_cb_slots[N].user; \
        if (!u && g_cb_slots[N].logged < 2) { \
            g_cb_slots[N].logged++; \
            __android_log_print(4, "D60CamCompat", "get_mem slot=%d fd=%d sz=%u cnt=%u fixed user=0x%p", N, fd, (unsigned)sz, cnt, cookie); \
        } \
        return g_cb_slots[N].get_mem(fd, sz, cnt, cookie); \
    }

DEFINE_CB_TRAMPS(0)
DEFINE_CB_TRAMPS(1)
DEFINE_CB_TRAMPS(2)
DEFINE_CB_TRAMPS(3)

static const cam_notify_cb g_tramp_notify[4] = { tramp_notify_0, tramp_notify_1, tramp_notify_2, tramp_notify_3 };
static const cam_data_cb g_tramp_data[4] = { tramp_data_0, tramp_data_1, tramp_data_2, tramp_data_3 };
static const cam_data_ts_cb g_tramp_data_ts[4] = { tramp_data_ts_0, tramp_data_ts_1, tramp_data_ts_2, tramp_data_ts_3 };
static const cam_get_mem_cb g_tramp_get_mem[4] = { tramp_get_mem_0, tramp_get_mem_1, tramp_get_mem_2, tramp_get_mem_3 };

void _ZN7android14Cam1DeviceBase12setCallbacksEPFviiiPvEPFviPK13camera_memoryjP21camera_frame_metadataS1_EPFvxiS6_jS1_EPFPS4_ijjS1_ES1_(
    void *self, cam_notify_cb notify, cam_data_cb data,
    cam_data_ts_cb data_ts, cam_get_mem_cb get_mem, void *user) {
    static cam_set_callbacks_fn real_fn = 0;
    static const char *sym =
        "_ZN7android14Cam1DeviceBase12setCallbacksEPFviiiPvEPFviPK13camera_memoryjP21camera_frame_metadataS1_EPFvxiS6_jS1_EPFPS4_ijjS1_ES1_";
    if (!real_fn) {
        void *libcam = dlopen("libcam.device1.so", 2);
        if (!libcam) libcam = dlopen("/system/d60/stock-cam/libcam.device1.so", 2);
        if (libcam) real_fn = (cam_set_callbacks_fn)dlsym(libcam, sym);
        if (!real_fn) real_fn = (cam_set_callbacks_fn)dlsym((void *)-2, sym);
        if (!real_fn || real_fn == _ZN7android14Cam1DeviceBase12setCallbacksEPFviiiPvEPFviPK13camera_memoryjP21camera_frame_metadataS1_EPFvxiS6_jS1_EPFPS4_ijjS1_ES1_) {
            __android_log_print(6, "D60CamCompat", "resolve Cam1DeviceBase::setCallbacks bad=%p err=%s", real_fn, dlerror());
            real_fn = 0;
            return;
        }
        __android_log_print(4, "D60CamCompat", "resolved real Cam1DeviceBase::setCallbacks=%p (libcam=%p)", real_fn, libcam);
    }
    int idx = -1;
    for (int i = 0; i < 4; i++) {
        if (g_cb_slots[i].self == self) { idx = i; break; }
    }
    if (idx < 0) {
        for (int i = 0; i < 4; i++) {
            if (!g_cb_slots[i].self) { idx = i; break; }
        }
    }
    if (idx < 0) idx = (int)(g_cb_next++ & 3);
    g_cb_slots[idx].self = self;
    g_cb_slots[idx].user = user;
    g_cb_slots[idx].notify = notify;
    g_cb_slots[idx].data = data;
    g_cb_slots[idx].data_ts = data_ts;
    g_cb_slots[idx].get_mem = get_mem;
    g_cb_slots[idx].logged = 0;
    __android_log_print(4, "D60CamCompat", "hooked setCallbacks slot=%d self=%p user=%p get_mem=%p", idx, self, user, get_mem);
    real_fn(
        self,
        notify ? g_tramp_notify[idx] : 0,
        data ? g_tramp_data[idx] : 0,
        data_ts ? g_tramp_data_ts[idx] : 0,
        get_mem ? g_tramp_get_mem[idx] : 0,
        user);
}

/* 8. Wrap preview_stream_ops so MTK Android 5 StreamImgBuf can safely read ANativeWindowBuffer
 *    fields at (buffer_handle_t* - 0x3c), where Oreo camera.device@1.0-impl returns a raw pointer. */
typedef const void *d60_buffer_handle_t;

struct d60_preview_stream_ops {
    int (*dequeue_buffer)(struct d60_preview_stream_ops *w, d60_buffer_handle_t **buffer, int *stride);
    int (*enqueue_buffer)(struct d60_preview_stream_ops *w, d60_buffer_handle_t *buffer);
    int (*cancel_buffer)(struct d60_preview_stream_ops *w, d60_buffer_handle_t *buffer);
    int (*set_buffer_count)(struct d60_preview_stream_ops *w, int count);
    int (*set_buffers_geometry)(struct d60_preview_stream_ops *w, int width, int height, int format);
    int (*set_crop)(struct d60_preview_stream_ops *w, int left, int top, int right, int bottom);
    int (*set_usage)(struct d60_preview_stream_ops *w, int usage);
    int (*set_swap_interval)(struct d60_preview_stream_ops *w, int interval);
    int (*get_min_undequeued_buffer_count)(const struct d60_preview_stream_ops *w, int *count);
    int (*lock_buffer)(struct d60_preview_stream_ops *w, d60_buffer_handle_t *buffer);
    int (*set_timestamp)(struct d60_preview_stream_ops *w, int64_t timestamp);
};

struct d60_fake_anwb {
    uint32_t magic;
    uint32_t version;
    uint32_t reserved[4];
    void (*incRef)(void *);
    void (*decRef)(void *);
    int width;
    int height;
    int stride;
    int format;
    int usage;
    uint32_t reserved2[2];
    d60_buffer_handle_t handle;
    uint32_t pad[2];
    d60_buffer_handle_t *real_ptr;
    int in_use;
    struct d60_preview_stream_ops *owner_win;
};

_Static_assert(offsetof(struct d60_fake_anwb, incRef) == 0x18, "anwb incRef");
_Static_assert(offsetof(struct d60_fake_anwb, decRef) == 0x1c, "anwb decRef");
_Static_assert(offsetof(struct d60_fake_anwb, width) == 0x20, "anwb width");
_Static_assert(offsetof(struct d60_fake_anwb, height) == 0x24, "anwb height");
_Static_assert(offsetof(struct d60_fake_anwb, stride) == 0x28, "anwb stride");
_Static_assert(offsetof(struct d60_fake_anwb, format) == 0x2c, "anwb format");
_Static_assert(offsetof(struct d60_fake_anwb, usage) == 0x30, "anwb usage");
_Static_assert(offsetof(struct d60_fake_anwb, handle) == 0x3c, "anwb handle");
_Static_assert(offsetof(struct d60_fake_anwb, real_ptr) == 0x48, "anwb real_ptr");

struct d60_win_wrap {
    struct d60_preview_stream_ops ops;
    void *self;
    struct d60_preview_stream_ops *real_win;
    int w, h, fmt, usage;
    int logged;
    struct d60_fake_anwb pool[16];
};

static struct d60_win_wrap g_wins[2];
static unsigned g_win_next;

static void d60_anwb_noop(void *base) { (void)base; }

static int d60_lookup_buf(
    struct d60_win_wrap *ctx, d60_buffer_handle_t *buf, int release,
    d60_buffer_handle_t **out_real, struct d60_preview_stream_ops **out_win) {
    for (int i = 0; i < 16; i++) {
        if (&ctx->pool[i].handle == buf) {
            d60_buffer_handle_t *rp = ctx->pool[i].real_ptr;
            struct d60_preview_stream_ops *ow = ctx->pool[i].owner_win;
            if (release) {
                ctx->pool[i].in_use = 0;
                ctx->pool[i].real_ptr = 0;
                ctx->pool[i].owner_win = 0;
            }
            if (!rp) return 0;
            *out_real = rp;
            *out_win = ow ? ow : ctx->real_win;
            return 1;
        }
    }
    *out_real = buf;
    *out_win = ctx->real_win;
    return 1;
}

static int d60_wrap_dequeue(struct d60_preview_stream_ops *w, d60_buffer_handle_t **out_buf, int *out_stride) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    struct d60_preview_stream_ops *real = ctx->real_win;
    if (!real || !real->dequeue_buffer) return -19;
    d60_buffer_handle_t *real_buf = 0;
    int stride = 0;
    int rc = real->dequeue_buffer(real, &real_buf, out_stride ? out_stride : &stride);
    if (rc != 0 || !real_buf) return rc;
    int s = out_stride ? *out_stride : stride;
    if (s <= 0) s = ctx->w;
    int idx = -1;
    for (int i = 0; i < 16; i++) {
        if (ctx->pool[i].in_use && ctx->pool[i].real_ptr == real_buf) { idx = i; break; }
    }
    if (idx < 0) {
        for (int i = 0; i < 16; i++) {
            if (!ctx->pool[i].in_use) { idx = i; break; }
        }
    }
    if (idx < 0) return -12;
    struct d60_fake_anwb *e = &ctx->pool[idx];
    e->magic = 0x5f626672u; /* '_bfr' */
    e->version = sizeof(struct d60_fake_anwb);
    e->incRef = d60_anwb_noop;
    e->decRef = d60_anwb_noop;
    e->width = ctx->w;
    e->height = ctx->h;
    e->stride = s;
    e->format = ctx->fmt;
    e->usage = ctx->usage;
    e->handle = *real_buf;
    e->real_ptr = real_buf;
    e->in_use = 1;
    e->owner_win = real;
    *out_buf = &e->handle;
    if (ctx->logged < 2) {
        ctx->logged++;
        __android_log_print(4, "D60CamCompat",
            "ANWB dequeue slot=%d real=%p fake=%p %dx%d stride=%d fmt=%d usage=0x%x",
            idx, real_buf, &e->handle, e->width, e->height, e->stride, e->format, (unsigned)e->usage);
    }
    return 0;
}

static int d60_wrap_enqueue(struct d60_preview_stream_ops *w, d60_buffer_handle_t *buf) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    d60_buffer_handle_t *real_buf = 0;
    struct d60_preview_stream_ops *win = 0;
    if (!d60_lookup_buf(ctx, buf, 1, &real_buf, &win)) return -22;
    if (!win || !win->enqueue_buffer) return -19;
    return win->enqueue_buffer(win, real_buf);
}

static int d60_wrap_cancel(struct d60_preview_stream_ops *w, d60_buffer_handle_t *buf) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    static int stale_logged = 0;
    d60_buffer_handle_t *real_buf = 0;
    struct d60_preview_stream_ops *win = 0;
    if (!d60_lookup_buf(ctx, buf, 1, &real_buf, &win)) {
        if (!stale_logged) {
            stale_logged = 1;
            __android_log_print(5, "D60CamCompat", "ignoring stale cancel_buffer fake=%p", buf);
        }
        return 0;
    }
    if (!win || !win->cancel_buffer) return -19;
    return win->cancel_buffer(win, real_buf);
}

static int d60_wrap_set_count(struct d60_preview_stream_ops *w, int count) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    if (!ctx->real_win || !ctx->real_win->set_buffer_count) return -19;
    return ctx->real_win->set_buffer_count(ctx->real_win, count);
}

static int d60_wrap_set_geom(struct d60_preview_stream_ops *w, int width, int height, int format) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    ctx->w = width;
    ctx->h = height;
    ctx->fmt = format;
    if (!ctx->real_win || !ctx->real_win->set_buffers_geometry) return -19;
    return ctx->real_win->set_buffers_geometry(ctx->real_win, width, height, format);
}

static int d60_wrap_set_crop(struct d60_preview_stream_ops *w, int l, int t, int r, int b) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    if (!ctx->real_win || !ctx->real_win->set_crop) return -19;
    return ctx->real_win->set_crop(ctx->real_win, l, t, r, b);
}

static int d60_wrap_set_usage(struct d60_preview_stream_ops *w, int usage) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    ctx->usage = usage;
    if (!ctx->real_win || !ctx->real_win->set_usage) return -19;
    return ctx->real_win->set_usage(ctx->real_win, usage);
}

static int d60_wrap_set_swap(struct d60_preview_stream_ops *w, int interval) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    if (!ctx->real_win || !ctx->real_win->set_swap_interval) return -19;
    return ctx->real_win->set_swap_interval(ctx->real_win, interval);
}

static int d60_wrap_get_min_undeq(const struct d60_preview_stream_ops *w, int *count) {
    const struct d60_win_wrap *ctx = (const struct d60_win_wrap *)w;
    if (!ctx->real_win || !ctx->real_win->get_min_undequeued_buffer_count) return -19;
    return ctx->real_win->get_min_undequeued_buffer_count(ctx->real_win, count);
}

static int d60_wrap_lock(struct d60_preview_stream_ops *w, d60_buffer_handle_t *buf) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    d60_buffer_handle_t *real_buf = 0;
    struct d60_preview_stream_ops *win = 0;
    if (!d60_lookup_buf(ctx, buf, 0, &real_buf, &win)) return -22;
    if (!win || !win->lock_buffer) return -19;
    return win->lock_buffer(win, real_buf);
}

static int d60_wrap_set_ts(struct d60_preview_stream_ops *w, int64_t ts) {
    struct d60_win_wrap *ctx = (struct d60_win_wrap *)w;
    if (!ctx->real_win || !ctx->real_win->set_timestamp) return -19;
    return ctx->real_win->set_timestamp(ctx->real_win, ts);
}

int _ZN7android14Cam1DeviceBase16setPreviewWindowEP18preview_stream_ops(
    void *self, struct d60_preview_stream_ops *window) {
    typedef int (*set_win_fn)(void *, struct d60_preview_stream_ops *);
    static set_win_fn real_fn = 0;
    static const char *sym = "_ZN7android14Cam1DeviceBase16setPreviewWindowEP18preview_stream_ops";
    if (!real_fn) {
        void *libcam = dlopen("libcam.device1.so", 2);
        if (!libcam) libcam = dlopen("/system/d60/stock-cam/libcam.device1.so", 2);
        if (libcam) real_fn = (set_win_fn)dlsym(libcam, sym);
        if (!real_fn) real_fn = (set_win_fn)dlsym((void *)-2, sym);
        if (!real_fn || real_fn == _ZN7android14Cam1DeviceBase16setPreviewWindowEP18preview_stream_ops) {
            __android_log_print(6, "D60CamCompat", "resolve Cam1DeviceBase::setPreviewWindow bad=%p err=%s", real_fn, dlerror());
            real_fn = 0;
            return -38;
        }
        __android_log_print(4, "D60CamCompat", "resolved real Cam1DeviceBase::setPreviewWindow=%p", real_fn);
    }
    int idx = -1;
    for (int i = 0; i < 2; i++) {
        if (g_wins[i].self == self) { idx = i; break; }
    }
    if (!window) {
        int rc = real_fn(self, 0);
        if (idx >= 0) {
            for (int j = 0; j < 16; j++) {
                g_wins[idx].pool[j].in_use = 0;
                g_wins[idx].pool[j].real_ptr = 0;
                g_wins[idx].pool[j].owner_win = 0;
            }
            g_wins[idx].real_win = 0;
        }
        return rc;
    }
    struct d60_win_wrap *ctx = 0;
    if (idx < 0) {
        for (int i = 0; i < 2; i++) {
            if (!g_wins[i].self) { idx = i; break; }
        }
        if (idx < 0) idx = (int)(g_win_next++ & 1);
        ctx = &g_wins[idx];
        for (int j = 0; j < 16; j++) {
            ctx->pool[j].in_use = 0;
            ctx->pool[j].real_ptr = 0;
            ctx->pool[j].owner_win = 0;
        }
        ctx->self = self;
    } else {
        ctx = &g_wins[idx];
    }
    ctx->real_win = window;
    ctx->logged = 0;
    ctx->ops.dequeue_buffer = d60_wrap_dequeue;
    ctx->ops.enqueue_buffer = d60_wrap_enqueue;
    ctx->ops.cancel_buffer = d60_wrap_cancel;
    ctx->ops.set_buffer_count = d60_wrap_set_count;
    ctx->ops.set_buffers_geometry = d60_wrap_set_geom;
    ctx->ops.set_crop = d60_wrap_set_crop;
    ctx->ops.set_usage = d60_wrap_set_usage;
    ctx->ops.set_swap_interval = d60_wrap_set_swap;
    ctx->ops.get_min_undequeued_buffer_count = d60_wrap_get_min_undeq;
    ctx->ops.lock_buffer = d60_wrap_lock;
    ctx->ops.set_timestamp = d60_wrap_set_ts;
    __android_log_print(4, "D60CamCompat", "hooked setPreviewWindow slot=%d self=%p real=%p wrap=%p", idx, self, window, &ctx->ops);
    return real_fn(self, &ctx->ops);
}
