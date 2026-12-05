#!/usr/bin/env python3
"""Host regression test for phone-union-one-volume.patch: identity, visflags, vfs_flags, getattrlist packing and opt-out."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
patch = (root / 'patches/xnu/phone-union-one-volume.patch').read_text()

# Extract the exact vfs_subr.c helpers from the patch.
lines = patch.splitlines()
start = next(i for i, l in enumerate(lines) if l == '+static int native_union_one_volume_state = 0; /* 0 = unset, 1 = disabled, 2 = enabled */')
end = next(i for i in range(start, len(lines)) if lines[i].startswith('--- a/bsd/vfs/vfs_syscalls.c'))
subr_source = '\n'.join(l[1:] for l in lines[start:end] if l.startswith('+'))

# Extract native_union_pack_top from the vfs_attrlist.c hunk.
pack_start = next(i for i, l in enumerate(lines) if l == '+static mount_t')
pack_end = next(i for i in range(pack_start, len(lines)) if lines[i] == '+}') + 1
pack_source = '\n'.join(l[1:] for l in lines[pack_start:pack_end] if l.startswith('+'))

# Extract vfs_flags from the kpi_vfs.c hunk.
vf_start = next(i for i, l in enumerate(lines) if l == ' uint64_t')
vf_end = next(i for i in range(vf_start, len(lines)) if lines[i] == ' }') + 1
vf_source = '\n'.join((l[1:] if l.startswith(('+', ' ')) else '') for l in lines[vf_start:vf_end] if not l.startswith('-'))

# Verify every required callsite exists in the patch.
for required in (
    '+	struct mount    *uu_native_union_bulk;',
    '+	int native_union = (cache_mount->mnt_flag & MNT_UNION) &&',
    '+		vinfo->vi_fsid = native_union_identity(vp->v_mount)->mnt_vfsstat.f_fsid;',
    '+		flags &= ~(uint64_t)MNT_UNION;',
    '+	if (!(vap->va_vaflags & VA_REALFSID) && vp->v_mount != NULL) {',
    '+		if (native_union_identity(mp) != mp) {',
    '+			sfs->f_flags = native_union_visflags(mp);',
    '+	sfs->f_flags = native_union_visflags(mp);',
    '+		sfs.f_flags = native_union_visflags(mp);',
    '+	mp = native_union_identity(vp->v_mount);',
    '+	if (native_union_identity(mp) != mp) {',
    '+		mount_t union_mp = native_union_identity(vp->v_mount);',
    '+	mnt = native_union_identity(vp->v_mount);',
    '+	if (!vnode_isvroot(vp) || vp->v_mount != mnt) {',
    '+	const mount_t union_top = native_union_pack_top(mp, vp);',
    '+			ut->uu_native_union_bulk = dvp->v_mount;',
    '+		    (error == EJUSTRETURN && dp->v_mount != NULL && vfs_isrdonly(dp->v_mount))) &&',
    '+			if (error == 0 && dp->v_mount == tdp->v_mount) {',
):
    assert required in patch, f'Missing hunk: {required}'

harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define NULLVP NULL
#define VROOT 0x000001u
#define MNT_RDONLY 0x00000001u
#define MNT_UNION 0x00000020u
#define MNT_ROOTFS 0x00004000u
#define MNT_VISFLAGMASK 0xffffffffu
#define MNT_CMDFLAGS 0x00000000u
#define __improbable(x) (x)
#define os_atomic_load(p, order) (*(p))
#define os_atomic_store(p, v, order) (*(p) = (v))

struct vnode;
struct mount {
    uint32_t mnt_flag;
    struct vnode *mnt_vnodecovered;
    uint32_t fsid0;
};
struct vnode {
    struct mount *v_mount;
    uint32_t v_flag;
};
struct uthread {
    struct mount *uu_native_union_bulk;
};
typedef struct mount *mount_t;
typedef struct vnode *vnode_t;

static vnode_t rootvnode = NULL;
static struct uthread g_uthread = { NULL };
static struct uthread *current_uthread(void) { return &g_uthread; }
static int boot_arg_present = 0;
static uint32_t boot_arg_value = 1;

static int PE_parse_boot_argn(const char *key, void *out, size_t size) {
    assert(!strcmp(key, "pagani-union-one-vol") && size == sizeof(uint32_t));
    if (!boot_arg_present) return 0;
    memcpy(out, &boot_arg_value, size);
    return 1;
}
''' + subr_source + '\n' + pack_source + '\n' + vf_source + r'''
int main(void) {
    struct mount os_root = { MNT_RDONLY | MNT_ROOTFS, NULL, 0x1000009 };
    struct vnode os_root_vp = { &os_root, VROOT };
    struct mount sys_union = { MNT_RDONLY | MNT_UNION, &os_root_vp, 0x1000005 };
    struct vnode sys_root_vp = { &sys_union, VROOT };
    struct mount data_vol = { 0, NULL, 0x100000a };
    struct mount bind_apps = { 0, NULL, 0x100000b };
    struct vnode lockdownd_vp = { &os_root, 0 };
    struct vnode system_vp = { &sys_union, 0 };
    struct vnode data_vp = { &data_vol, 0 };

    // Before SystemOS mounts: rootvnode points to OS root; no remapping.
    rootvnode = &os_root_vp;
    assert(native_union_identity(&os_root) == &os_root);
    assert(native_union_identity(NULL) == NULL);
    assert(native_union_visflags(&os_root) == (MNT_RDONLY | MNT_ROOTFS));

    // After SystemOS union-mounts over OS root: OS root maps to SystemOS, others stay untouched.
    rootvnode = &sys_root_vp;
    assert(native_union_identity(&os_root) == &sys_union);
    assert(native_union_identity(&sys_union) == &sys_union);
    assert(native_union_identity(&data_vol) == &data_vol);
    assert(native_union_identity(&bind_apps) == &bind_apps);
    assert(native_union_identity(NULL) == NULL);

    // statfs / getfsstat visflags: root union exposes BOTH MNT_ROOTFS and MNT_UNION; others unchanged.
    assert(native_union_visflags(&sys_union) == (MNT_RDONLY | MNT_UNION | MNT_ROOTFS));
    assert(native_union_visflags(&data_vol) == 0);
    // Kext vfs_flags hides MNT_UNION on root union (Sandbox compatibility) while preserving MNT_RDONLY.
    assert(vfs_flags(&sys_union) == MNT_RDONLY);
    assert((sys_union.mnt_flag & MNT_UNION) != 0);
    assert(vfs_flags(&os_root) == (MNT_RDONLY | MNT_ROOTFS));

    // Non-root union mount (covering non-VROOT vnode) keeps MNT_UNION and does not gain MNT_ROOTFS.
    struct vnode subdir_vp = { &os_root, 0 };
    struct mount sub_union = { MNT_RDONLY | MNT_UNION, &subdir_vp, 0x100000c };
    assert(native_union_visflags(&sub_union) == (MNT_RDONLY | MNT_UNION));
    assert(vfs_flags(&sub_union) == (MNT_RDONLY | MNT_UNION));

    // getattrlist / getattrlistbulk packing (including vnode-less bulk via uu_native_union_bulk).
    assert(native_union_pack_top(&os_root, &lockdownd_vp) == &sys_union);
    assert(native_union_pack_top(NULL, &lockdownd_vp) == &sys_union);
    assert(native_union_pack_top(&os_root, NULL) == &sys_union);
    assert(native_union_pack_top(NULL, NULL) == NULL);
    g_uthread.uu_native_union_bulk = &os_root;
    assert(native_union_pack_top(NULL, NULL) == &sys_union);
    g_uthread.uu_native_union_bulk = &sys_union;
    assert(native_union_pack_top(NULL, NULL) == NULL);
    g_uthread.uu_native_union_bulk = NULL;
    assert(native_union_pack_top(&sys_union, &system_vp) == NULL);
    assert(native_union_pack_top(&data_vol, &data_vp) == NULL);

    // Non-union mount covering OS root must not trigger remapping.
    sys_union.mnt_flag = MNT_RDONLY;
    assert(native_union_identity(&os_root) == &os_root);
    assert(native_union_visflags(&sys_union) == MNT_RDONLY);
    sys_union.mnt_flag = MNT_RDONLY | MNT_UNION;

    // Missing covered vnode or rootvnode must be safe.
    sys_union.mnt_vnodecovered = NULL;
    assert(native_union_identity(&os_root) == &os_root);
    assert(native_union_visflags(&sys_union) == (MNT_RDONLY | MNT_UNION));
    assert(vfs_flags(&sys_union) == (MNT_RDONLY | MNT_UNION));
    sys_union.mnt_vnodecovered = &os_root_vp;
    rootvnode = NULL;
    assert(native_union_identity(&os_root) == &os_root);
    rootvnode = &sys_root_vp;

    // Opt-out boot-arg pagani-union-one-vol=0 disables identity, visflags and vfs_flags hiding cleanly.
    native_union_one_volume_state = 0;
    boot_arg_present = 1;
    boot_arg_value = 0;
    assert(native_union_identity(&os_root) == &os_root);
    assert(native_union_visflags(&sys_union) == (MNT_RDONLY | MNT_UNION));
    assert(vfs_flags(&sys_union) == (MNT_RDONLY | MNT_UNION));
    assert(native_union_pack_top(&os_root, &lockdownd_vp) == NULL);

    // Explicit pagani-union-one-vol=1 enables everything.
    native_union_one_volume_state = 0;
    boot_arg_value = 1;
    assert(native_union_identity(&os_root) == &sys_union);
    assert(native_union_visflags(&sys_union) == (MNT_RDONLY | MNT_UNION | MNT_ROOTFS));
    assert(vfs_flags(&sys_union) == MNT_RDONLY);

    printf("PASS: union one-volume identity, MNT_ROOTFS visflags, kext vfs_flags, getattrlist/bulk packing and opt-out\n");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='pagani-union-one-vol-') as directory:
    path = Path(directory)
    (path / 'test.c').write_text(harness)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', str(path / 'test.c'), '-o', str(path / 'test')], check=True)
    subprocess.run([str(path / 'test')], check=True)
