/* Temporary Oreo FB HAL adapter for this 480x800 M8; no partition writes. */
#include <stdint.h>
#include <stddef.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <linux/fb.h>
#include <string.h>
#include "fb_copy_arm.h"
extern int dprintf(int,const char *,...);
extern void *dlsym(void *,const char *);
extern int *__errno(void);
struct bionic_timespec { int32_t sec,nsec; };
extern int clock_gettime(int,struct bionic_timespec *);
static uint64_t now_ns(void) {
 struct bionic_timespec ts;clock_gettime(1,&ts);
 return (uint64_t)(uint32_t)ts.sec*1000000000u+(uint32_t)ts.nsec;
}
/* Bionic API 27 mmap takes 32-bit off_t; musl headers describe 64-bit off_t. */
extern void *m8_mmap(void *,size_t,int,int,int,int32_t) __asm__("mmap");
typedef const void *buffer_handle_t;
typedef struct hw_module_t hw_module_t;
typedef struct hw_device_t hw_device_t;
typedef struct { int (*open)(const hw_module_t *,const char *,hw_device_t **); } methods_t;
struct hw_module_t {
 uint32_t tag; uint16_t module_api_version,hal_api_version;
 const char *id,*name,*author; methods_t *methods; void *dso; uint32_t reserved[25];
};
struct hw_device_t {
 uint32_t tag,version; hw_module_t *module; uint32_t reserved[12]; int (*close)(hw_device_t *);
};
typedef struct fbdev {
 hw_device_t common; uint32_t flags,width,height; int stride,format;
 float xdpi,ydpi,fps; int minSwapInterval,maxSwapInterval,numFramebuffers,reserved[7];
 int (*setSwapInterval)(struct fbdev *,int);
 int (*setUpdateRect)(struct fbdev *,int,int,int,int);
 int (*post)(struct fbdev *,buffer_handle_t);
} fbdev_t;
typedef struct gralloc {
 hw_module_t common;
 int (*registerBuffer)(const struct gralloc *,buffer_handle_t);
 int (*unregisterBuffer)(const struct gralloc *,buffer_handle_t);
 int (*lock)(const struct gralloc *,buffer_handle_t,int,int,int,int,int,void **);
 int (*unlock)(const struct gralloc *,buffer_handle_t);
} gralloc_t;
_Static_assert(sizeof(hw_module_t)==128,"32-bit hardware module ABI");
_Static_assert(sizeof(hw_device_t)==64,"32-bit hardware device ABI");
_Static_assert(offsetof(fbdev_t,post)==144,"Oreo fb post ABI");
static gralloc_t *gralloc;
static int (*original_open)(const hw_module_t *,const char *,hw_device_t **);
static methods_t methods;
static int fb=-1;
static unsigned char *pixels;
static struct fb_var_screeninfo var;
static struct fb_fix_screeninfo fix;
static unsigned frames;
static uint64_t times[4],max_post;

static int post(fbdev_t *dev,buffer_handle_t handle) {
 if(fb<0) {
  fb=open("/dev/graphics/fb0",O_RDWR|O_CLOEXEC);
  if(fb<0 || ioctl(fb,FBIOGET_VSCREENINFO,&var) || ioctl(fb,FBIOGET_FSCREENINFO,&fix))return -5;
  if(var.xres!=400 || var.yres!=960 || var.bits_per_pixel!=32 || fix.smem_len>16*1024*1024)return -22;
  pixels=m8_mmap(0,fix.smem_len,PROT_READ|PROT_WRITE,MAP_SHARED,fb,0);
  if(pixels==MAP_FAILED) { dprintf(2,"M8_FB_POST mmap errno=%d\n",*__errno());close(fb);fb=-1;pixels=0;return -12; }
  dprintf(2,"M8_FB_POST init %ux%u source_format=%d stride=%d destination_stride=%u rgba_offsets=%u,%u,%u,%u\n",var.xres,var.yres,dev->format,dev->stride,fix.line_length,var.red.offset,var.green.offset,var.blue.offset,var.transp.offset);
 }
 if(!pixels || pixels==MAP_FAILED)return -12;
 void *src=0;
 uint64_t t0=now_ns();
 int rc=gralloc->lock(gralloc,handle,3,0,0,dev->width,dev->height,&src);
 uint64_t t1=now_ns();
 if(rc || !src) { dprintf(2,"M8_FB_POST lock rc=%d\n",rc); return rc?rc:-22; }
 unsigned src_stride=(unsigned)dev->stride;
 int src_format=dev->format;
 if(handle) {
  const int32_t *h=(const int32_t *)handle;
  if(h[0]==12 && (h[1]+h[2])>=12 &&
     h[8]==(int32_t)var.xres && h[9]==(int32_t)var.yres &&
     h[11]>=(int32_t)var.xres && h[11]<=(int32_t)(var.xres+128)) {
   src_stride=(unsigned)h[11];
   if(h[10]==1 || h[10]==5) src_format=h[10];
  }
 }
 unsigned page=(frames%2)*var.yres;
 if((page+var.yres)*fix.line_length>fix.smem_len)page=0;
 for(unsigned y=0;y<var.yres;y++) {
  const unsigned char *s=(unsigned char *)src+y*src_stride*4;
  uint32_t *d=(uint32_t *)(pixels+(page+y)*fix.line_length);
  if(var.red.length==8 && var.green.length==8 && var.blue.length==8 &&
     var.transp.offset==24 && var.green.offset==8 &&
     ((src_format==5 && var.red.offset==16 && var.blue.offset==0) ||
      (src_format==1 && var.red.offset==0 && var.blue.offset==16))) {
   /* Word bursts outperform NEON on this uncached graphics mapping. */
   m8_copy_arm(d,s,var.xres*4);
   continue;
  }
  for(unsigned x=0;x<var.xres;x++) {
   unsigned r=s[x*4],g=s[x*4+1],b=s[x*4+2];
   if(src_format==5) { unsigned t=r;r=b;b=t; }
   d[x]=(r<<var.red.offset)|(g<<var.green.offset)|(b<<var.blue.offset)|(255u<<var.transp.offset);
  }
 }
 uint64_t t2=now_ns();
 gralloc->unlock(gralloc,handle);
 uint64_t t3=now_ns();
 var.xoffset=0;var.yoffset=page;var.activate=FB_ACTIVATE_NOW|FB_ACTIVATE_FORCE;
 rc=ioctl(fb,FBIOPAN_DISPLAY,&var);
 uint64_t t4=now_ns();
 times[0]+=t1-t0;times[1]+=t2-t1;times[2]+=t3-t2;times[3]+=t4-t3;
 if(t4-t0>max_post)max_post=t4-t0;
 if(frames%30==29) {
  dprintf(2,"M8_FB_PERF n=30 lock_us=%llu copy_us=%llu unlock_us=%llu pan_us=%llu max_post_us=%llu\n",times[0]/30000,times[1]/30000,times[2]/30000,times[3]/30000,max_post/1000);
  for(unsigned i=0;i<4;i++)times[i]=0;max_post=0;
 }
 if(!frames || rc)dprintf(2,"M8_FB_POST frame=%u src_stride=%u src_format=%d pan_rc=%d errno=%d\n",frames,src_stride,src_format,rc,rc?*__errno():0);
 frames++;
 return rc?-5:0;
}
static int open_device(const hw_module_t *module,const char *name,hw_device_t **out) {
 int rc=original_open(module,name,out);
 if(!rc && !strcmp(name,"fb0")) {
  fbdev_t *dev=(fbdev_t *)*out;dev->post=post;
  dprintf(2,"M8_FB_POST installed for %s format=%d\n",name,dev->format);
 }
 return rc;
}
int hw_get_module(const char *id,const hw_module_t **out) {
 static int (*next)(const char *,const hw_module_t **);
 /* 32-bit Bionic uses -2 for RTLD_NEXT (-1 means RTLD_DEFAULT). */
 if(!next)next=dlsym((void *)-2,"hw_get_module");
 if(!next)return -2;
 int rc=next(id,out);
 if(!rc && !strcmp(id,"gralloc") && !gralloc) {
  gralloc=(gralloc_t *)*out;original_open=gralloc->common.methods->open;
  methods.open=open_device;gralloc->common.methods=&methods;
 }
 return rc;
}
