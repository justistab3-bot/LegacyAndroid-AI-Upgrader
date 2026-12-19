/* ARM word bursts avoid byte accesses when reading uncached graphics memory. */
static void m8_copy_arm(void *dst,const void *src,unsigned bytes) {
 unsigned char *d=dst;const unsigned char *s=src;
 __asm__ volatile(
  "1:\n"
  "ldmia %1!, {r3-r10}\n"
  "stmia %0!, {r3-r10}\n"
  "subs %2, %2, #32\n"
  "bne 1b\n"
  : "+r"(d), "+r"(s), "+r"(bytes)
  : : "r3","r4","r5","r6","r7","r8","r9","r10","cc","memory");
}
