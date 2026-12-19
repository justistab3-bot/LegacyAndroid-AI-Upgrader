/* Original D60 3.10.54 binary ABI. Verified directly from D60 stock disassembly. */
#ifndef D60_ABI_H
#define D60_ABI_H
#define D60_FIELD(type, object, offset) (*(type *)((char *)(object)+(offset)))
static inline pid_t d60_pid(struct task_struct *t)
{ return D60_FIELD(pid_t, t, 0x268); }
static inline struct task_struct *d60_leader(struct task_struct *t)
{ return D60_FIELD(struct task_struct *, t, 0x288); }
static inline kuid_t d60_euid(struct task_struct *t)
{ return D60_FIELD(kuid_t, D60_FIELD(void *, t, 0x354), 0x14); }
static inline unsigned long d60_rlimit(struct task_struct *t, unsigned int n)
{ return ACCESS_ONCE(D60_FIELD(unsigned long, D60_FIELD(void *, t, 0x40c), 0x168 + n * 8)); }
static inline void d60_unlock_sighand(struct task_struct *t, unsigned long *flags)
{ spin_unlock_irqrestore((spinlock_t *)((char *)D60_FIELD(void *, t, 0x410) + 0x504), *flags); }
static inline void *d60_inode_private(struct inode *i)
{ return D60_FIELD(void *, i, 0x154); }
/* Avoid reference slab-cache indexing; __kmalloc is a stock function. */
static inline void *d60_kzalloc(size_t size, gfp_t flags)
{ return __kmalloc(size, flags | __GFP_ZERO); }
/* Match D60 stock Binder's exact allocation and page mapping paths. */
static inline struct page *d60_alloc_page(void)
{ return __alloc_pages_nodemask(0x80d2, 0, (struct zonelist *)0xc0b96540, NULL); }
static inline pgprot_t d60_page_kernel(void)
{ return __pgprot(D60_FIELD(unsigned long, (void *)0xc0b9bd1c, 0) | 0x200); }
#endif
