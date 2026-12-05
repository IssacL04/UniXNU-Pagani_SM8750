#!/usr/bin/env python3
"""Check the actual pre-launch XML merge and atomic policy replacement."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
patch = (root / 'patches/xnu/phone-usb-launch-policy.patch').read_text()
source = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
source = source[:source.index('\n\tpagani_usb_launch_policy(p, scratch);')]
harness = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
typedef void *proc_t;
typedef uintptr_t user_addr_t;
typedef void *vfs_context_t;
typedef void *vnode_t;
#define NULLVP NULL
#define FREAD 1
#define O_NOFOLLOW 2
#define VREG 3
#define UIO_READ 4
#define UIO_SYSSPACE 5
#define IO_NOAUTH 6
struct rename_args { user_addr_t from, to; };
static unsigned enabled = 1, writes, renames, closed;
static int open_error, read_error, write_error, rename_error, regular = 1;
static char original[4096], saved[4096];
static const char policy[] = "<?xml version=\"1.0\"?><plist version=\"1.0\"><dict>\n<key>com.apple.watchdogd</key><true/>\n<key>keep</key><false/>\n</dict></plist>\n";
static int PE_parse_boot_argn(const char *key, void *out, size_t size) {
 assert(!strcmp(key,"pagani-usb") && size == sizeof(enabled)); memcpy(out,&enabled,size); return 1;
}
static vfs_context_t vfs_context_current(void) { return NULL; }
static void *vfs_context_ucred(vfs_context_t c) { return c; }
static int vnode_open(const char *path, int flags, int mode, int unused, vnode_t *vp, vfs_context_t ctx) {
 (void)mode; (void)unused; (void)ctx; assert(strstr(path,"/disabled.plist") && (flags & O_NOFOLLOW)); *vp=(void *)1; return open_error;
}
static int vnode_vtype(vnode_t v) { (void)v; return regular ? VREG : 99; }
static int vnode_close(vnode_t v, int f, vfs_context_t c) { (void)v; (void)f; (void)c; closed++; return 0; }
static int vn_rdwr(int rw, vnode_t v, char *data, int size, int off, int seg, int flags, void *cred, int *resid, proc_t p) {
 (void)rw; (void)v; (void)off; (void)seg; (void)flags; (void)cred; (void)p;
 size_t n=strlen(original); if(n>(size_t)size)n=size; memcpy(data,original,n); *resid=size-n; return read_error;
}
static int native_gpu_addon_write(const char *path, const uint8_t *data, uint64_t size, uint32_t mode, vfs_context_t ctx) {
 (void)ctx; assert(strstr(path,"/disabled.pagani-tmp") && mode==0644 && size<sizeof(saved)); writes++;
 memcpy(saved,data,size); saved[size]=0; return write_error;
}
static int copyout(const void *src, user_addr_t dst, size_t n) { memcpy((void *)dst,src,n); return 0; }
static int policy_rename(proc_t p, struct rename_args *req, int32_t *r) {
 (void)p; (void)r; assert(strstr((char *)req->from,"disabled.pagani-tmp") && strstr((char *)req->to,"disabled.plist"));
 renames++; if (!rename_error) strcpy(original,saved); return rename_error;
}
static char *strnstr(const char *s, const char *needle, size_t n) {
 size_t len = strlen(needle);
 for (size_t i=0; i+len<=n && s[i]; i++) if (!strncmp(s+i,needle,len)) return (char *)s+i;
 return NULL;
}
#define rename policy_rename
''' + source + r'''
int main(void) {
 char b[4096], before[4096], scratch[4096];
 strcpy(b,policy); assert(!pagani_usb_policy_merge(b,strlen(b),sizeof(b)));
 assert(strstr(b,"<key>keep</key><false/>") && strstr(b,"<key>com.apple.fairplayd.A2</key>\n\t<true/>"));
 strcpy(before,b); assert(!pagani_usb_policy_merge(b,strlen(b),sizeof(b)) && !strcmp(b,before));
 strcpy(b,policy); strcpy(before,b); assert(pagani_usb_policy_merge(b,strlen(b),strlen(b)+1)==EFBIG && !strcmp(b,before));
 const char *bad[]={"bplist00", "<?xml?><dict><dict></dict></dict></plist>", "<?xml?><dict>",
 "<?xml?><dict><key>com.apple.fairplayd.A2</key><false/></dict></plist>"};
 for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);i++){strcpy(b,bad[i]);assert(pagani_usb_policy_merge(b,strlen(b),sizeof(b))==EINVAL);}
 strcpy(b,policy); b[12]=0; assert(pagani_usb_policy_merge(b,sizeof(policy)-1,sizeof(b))==EINVAL);
 strcpy(original,policy); enabled=0; pagani_usb_launch_policy(NULL,(uintptr_t)scratch); assert(!writes && !renames && !closed);
 enabled=1; pagani_usb_launch_policy(NULL,(uintptr_t)scratch); assert(writes==1 && renames==1 && closed==1 && strstr(original,"fairplayd.A2"));
 for (int failure=0;failure<5;failure++) {
  strcpy(original,policy); writes=renames=0; open_error=read_error=write_error=rename_error=0; regular=1;
  if(failure==0)open_error=ENOENT;
  if(failure==1)read_error=EIO;
  if(failure==2)write_error=ENOSPC;
  if(failure==3)rename_error=EIO;
  if(failure==4)regular=0;
  pagani_usb_launch_policy(NULL,(uintptr_t)scratch);
  assert(!strcmp(original,policy));
  if(failure!=3)assert(!renames);
 }
}
'''
assert '+\tpagani_usb_launch_policy(p, scratch);' in patch
with tempfile.TemporaryDirectory(prefix='pagani-usb-policy-') as directory:
    path = Path(directory)
    (path / 'test.c').write_text(harness)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', str(path / 'test.c'), '-o', str(path / 'test')], check=True)
    subprocess.run([str(path / 'test')], check=True)
print('PASS: USB boot gate, preserved policy, idempotence, rejected invalid/oversized XML and original preserved on I/O failures')
