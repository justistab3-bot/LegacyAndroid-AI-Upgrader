/* Executes from reserved appended memory on D60, then runs unmodified stock binder_init. */
static volatile unsigned marker = 0x44363036; /* "D606" */
static long marker_ioctl(void *file, unsigned cmd, unsigned long arg)
{ return marker; }
static const struct { void *slot[27]; } fops = { .slot[8] = marker_ioctl };
static struct {
    int minor;
    const char *name;
    const void *fops;
    void *list[2];
    void *parent;
    void *this_device;
    const char *nodename;
    unsigned short mode;
} diagnostic = { .minor = 255, .name = "d60_append_probe", .fops = &fops, .mode = 0600 };
_Static_assert(sizeof(diagnostic) == 36, "stock miscdevice ABI");

int d60_append_probe(void)
{
    int (*printk)(const char *, ...) = (void *)0xc080bd30;
    int (*stock_binder_init)(void) = (void *)0xc0aa8f1c;
    int (*misc_register)(void *) = (void *)0xc02f7698;
    printk("\0016D60_APPEND_PROBE_v6: entered reserved code marker=%08x\n", marker);
    if (marker != 0x44363036)
        return -22;
    int ret = stock_binder_init();
    if (ret)
        return ret;
    return misc_register(&diagnostic);
}
