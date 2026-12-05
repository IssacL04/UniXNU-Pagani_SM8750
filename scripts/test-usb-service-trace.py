#!/usr/bin/env python3
"""Exercise the production pairing metadata filter, volume observations and renewed trace budget."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
root = Path(__file__).resolve().parents[1]
patch = (root / 'patches/xnu/phone-usb-service-trace.patch').read_text()
source = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
source = source[source.index('extern void boot_progress_trace'):source.index('\n#else')]
source = source.replace('extern void boot_progress_trace(const char *) __attribute__((weak_import));',
                        'static void (*boot_progress_trace)(const char *);')
calls = sorted(set(re.findall(r'SYS_\w+', source)))
harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef struct process { const char *name; } *proc_t;
typedef struct arguments { uint64_t uu_arg[8]; unsigned uu_rval[2]; } *uthread_t;
typedef struct {int val[2];} fsid_t;
struct statfs64 { char padding[72]; fsid_t f_fsid; uint32_t f_owner; uint32_t f_type; uint32_t f_flags; };
static unsigned usb=1,captured;
static bool supplied=true,bad_copy;
static uint64_t now;
static char last[160];
static const char *proc_best_name(proc_t p){return p->name;}
static int proc_pid(proc_t p){(void)p;return 70;}
static uint64_t mach_absolute_time(void){return now;}
static void absolutetime_to_nanoseconds(uint64_t t,uint64_t *out){*out=t;}
static bool PE_parse_boot_argn(const char *name,void *out,unsigned size){
    assert(!strcmp(name,"pagani-usb") && size==sizeof(usb));*(unsigned *)out=usb;return supplied;
}
static void capture(const char *text){++captured;snprintf(last,sizeof last,"%s",text);assert(!strstr(text,"PRIVATE_CERTIFICATE"));}
static int copyin(uint64_t src,void *dest,size_t n){if(bad_copy)return EFAULT;memcpy(dest,(const void *)(uintptr_t)src,n);return 0;}
static int copyinstr(uint64_t src,char *dest,size_t cap,size_t *length){
    if(bad_copy)return EFAULT;const char *s=(const char *)(uintptr_t)src;size_t n=strlen(s)+1;
    if(n>cap)return ENAMETOOLONG;memcpy(dest,s,n);*length=n;return 0;
}
''' + 'enum {' + ','.join(calls) + '};\n' + source + r'''
int main(void){
    struct process p={"lockdownd"};struct arguments u={{7,0,0},{0,0}};
    boot_progress_trace=capture;
    for(usb=0;usb<4;++usb){
        pagani_usb_service_mode=0;pagani_usb_service_window=0;captured=0;
        pagani_usb_service_trace(&p,SYS_accept,&u,true,0);assert(captured==(usb==1));
    }
    usb=1;supplied=false;pagani_usb_service_mode=0;captured=0;
    pagani_usb_service_trace(&p,SYS_accept,&u,true,0);assert(!captured);
    supplied=true;pagani_usb_service_mode=0;pagani_usb_service_window=0;
    p.name="lockdownd-copy";pagani_usb_service_trace(&p,SYS_accept,&u,true,0);assert(!captured);
    p.name="lockdownd";boot_progress_trace=NULL;pagani_usb_service_trace(&p,SYS_accept,&u,true,0);assert(!captured);
    boot_progress_trace=capture;pagani_usb_service_trace(&p,SYS_accept,&u,false,0);assert(!captured);
    char data[4096];memset(data,'x',sizeof data);
    const char *req="<key>Request</key>\n<string>Pair</string>";
    // The four-byte framing header contains NUL; certificates are ignored and a token crossing a copy boundary survives.
    memcpy(data,"\0\0\x10\0",4);memcpy(data+20,"PRIVATE_CERTIFICATE",19);memcpy(data+496,req,strlen(req));
    u.uu_arg[1]=(uintptr_t)data;u.uu_arg[2]=sizeof data;u.uu_rval[0]=sizeof data;
    struct arguments saved=u;
    pagani_usb_service_trace(&p,SYS_read,&u,true,0);assert(captured==1 && strstr(last,"rx") && strstr(last,"request=Pair"));
    assert(!memcmp(&u,&saved,sizeof u));
    const char *err="<key>Error</key><string>UserDeniedPairing</string>";
    memcpy(data+1000,err,strlen(err));pagani_usb_service_trace(&p,SYS_sendto,&u,true,0);
    assert(captured==2 && strstr(last,"tx") && strstr(last,"error=UserDeniedPairing"));
    bad_copy=true;pagani_usb_service_trace(&p,SYS_read,&u,true,0);assert(captured==2);bad_copy=false;
    memset(data,'x',sizeof data);pagani_usb_service_trace(&p,SYS_read,&u,true,0);assert(captured==2);
    memcpy(data+4,"bplist00",8);pagani_usb_service_trace(&p,SYS_read,&u,true,0);assert(captured==3 && strstr(last,"binary-plist"));
    pagani_usb_service_trace(&p,SYS_read,&u,true,EWOULDBLOCK);assert(captured==3);
    pagani_usb_service_trace(&p,SYS_read,&u,true,EIO);assert(captured==4 && strstr(last,"err="));
    struct statfs64 stat={.f_fsid={{0x1234,0x5678}}, .f_flags=0x4021};p.name="SpringBoard";
    u.uu_arg[0]=(uintptr_t)"/System";u.uu_arg[1]=(uintptr_t)&stat;
    pagani_usb_service_trace(&p,SYS_statfs64,&u,true,0);assert(captured==5 && strstr(last,"fsid=1234:5678") && strstr(last,"flags=4021"));
    u.uu_arg[0]=(uintptr_t)"/";
    pagani_usb_service_trace(&p,SYS_statfs64,&u,true,0);assert(captured==6 && strstr(last,"statfs / ") && strstr(last,"flags=4021"));
    u.uu_arg[0]=(uintptr_t)"/private/var/private-name";
    pagani_usb_service_trace(&p,SYS_statfs64,&u,true,0);assert(captured==6);
    u.uu_arg[0]=(uintptr_t)"/usr/libexec/lockdownd";bad_copy=true;
    pagani_usb_service_trace(&p,SYS_statfs64,&u,true,0);assert(captured==6);bad_copy=false;
    p.name="lockdownd";u.uu_arg[0]=7;
    for(unsigned i=0;i<100;++i)pagani_usb_service_trace(&p,SYS_accept,&u,true,0);
    assert(captured==64);
    now=30000000000ull;pagani_usb_service_trace(&p,SYS_accept,&u,true,0);assert(captured==65);
    // Uninteresting successful traffic never consumes the next pairing window.
    u.uu_arg[1]=(uintptr_t)data;memset(data,'x',sizeof data);
    for(unsigned i=0;i<600;++i)pagani_usb_service_trace(&p,SYS_read,&u,true,0);
    assert(captured==65 && (uint32_t)pagani_usb_service_window==1);
    const char *shorts[]={"<key>Request</key>","<key>Request</key><string>Pair", "<key>Request</key><string>PairExtra</string>"};
    for(unsigned i=0;i<3;++i)assert(!pagani_usb_plist_name(shorts[i],strlen(shorts[i]),"<key>Request</key>"));
}
'''
assert patch.count('+\tpagani_usb_service_trace(proc, code, uthread, true, error);') == 2
with tempfile.TemporaryDirectory(prefix='pagani-usbmux-trace-') as directory:
    path = Path(directory)
    (path / 'test.c').write_text(harness)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-Wno-misleading-indentation', '-fsanitize=address,undefined', str(path / 'test.c'), '-o', str(path / 'test')], check=True)
    subprocess.run([str(path / 'test')], check=True)
print('PASS: pairing names only, framed/split reads, volume IDs, renewed limit, copy faults and unchanged syscall arguments')
