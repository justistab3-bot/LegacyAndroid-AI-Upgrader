/* Coalesce scatter-gather writev() into one atomic write() for MT6582 /dev/stpbt.
 * Linux 3.10 stpbt implements .write only (no .aio_write), so H4Protocol::Send's
 * 2-iovec writev gets split into a 1-byte packet that panics CONSYS firmware. */
#include <stddef.h>
#include <stdint.h>
#include <sys/uio.h>
#include <unistd.h>

extern void *dlsym(void *, const char *);
extern int __android_log_print(int, const char *, const char *, ...);

static int g_bt_fd = -1;

ssize_t writev(int fd, const struct iovec *iov, int iovcnt) {
    static ssize_t (*next_writev)(int, const struct iovec *, int) = 0;
    static int logged = 0;
    if (iov && iovcnt > 1 && iovcnt <= 8) {
        size_t total = 0;
        for (int i = 0; i < iovcnt; i++) total += iov[i].iov_len;
        if (total > 0 && total <= 4096) {
            unsigned char buf[4096];
            size_t off = 0;
            for (int i = 0; i < iovcnt; i++) {
                const unsigned char *src = (const unsigned char *)iov[i].iov_base;
                for (size_t j = 0; j < iov[i].iov_len; j++) buf[off++] = src[j];
            }
            if (buf[0] == 0x01 && total >= 4) g_bt_fd = fd;
            if (logged < 20) {
                logged++;
                if (buf[0] == 0x01 && total >= 4) {
                    unsigned op = (unsigned)buf[1] | ((unsigned)buf[2] << 8);
                    unsigned plen = (unsigned)buf[3];
                    __android_log_print(4, "D60BtCompat",
                        "HCI_CMD #%d op=0x%04x plen=%u p=%02x %02x %02x %02x %02x %02x %02x %02x",
                        logged, op, plen,
                        plen > 0 ? buf[4] : 0, plen > 1 ? buf[5] : 0, plen > 2 ? buf[6] : 0, plen > 3 ? buf[7] : 0,
                        plen > 4 ? buf[8] : 0, plen > 5 ? buf[9] : 0, plen > 6 ? buf[10] : 0, plen > 7 ? buf[11] : 0);
                } else {
                    __android_log_print(4, "D60BtCompat",
                        "coalesced writev #%d fd=%d iovcnt=%d total=%u type=0x%02x",
                        logged, fd, iovcnt, (unsigned)total, buf[0]);
                }
            }
            return write(fd, buf, total);
        }
    }
    if (!next_writev) next_writev = dlsym((void *)-2, "writev");
    return next_writev ? next_writev(fd, iov, iovcnt) : -1;
}

ssize_t read(int fd, void *buf, size_t count) {
    static ssize_t (*next_read)(int, void *, size_t) = 0;
    if (!next_read) next_read = dlsym((void *)-2, "read");
    if (!next_read) return -1;
    ssize_t n = next_read(fd, buf, count);
    if (fd == g_bt_fd && n >= 6 && buf != 0) {
        unsigned char *p = (unsigned char *)buf;
        if (n == 14 && p[1] == 0x04 && p[2] == 0x10) {
            if (p[3] == 0x00 && p[5] > 1) {
                __android_log_print(4, "D60BtCompat", "clamped 0x1004 page=%u max_page=%u->1", p[4], p[5]);
                p[5] = 1;
            } else if (p[3] == 0x30) {
                p[3] = 0x00; p[4] = 2; p[5] = 2;
                for (int i = 6; i < 14; i++) p[i] = 0;
                __android_log_print(4, "D60BtCompat", "rewrote 0x1004 status 0x30->0x00");
            }
        }
    }
    return n;
}
