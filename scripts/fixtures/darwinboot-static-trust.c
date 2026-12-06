// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <Uefi.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "WindowSize.h"

#define BLOCK_SIZE SIZE_2MB
#define MAX_SEGMENTS 64
#include "loader-types.inc"
#include "reserve-cache.inc"

// Exercise the loader's address arithmetic before it writes into EFI-owned RAM.
EFI_STATUS plan(UINT64 image, UINT32 subtype, UINT64 Address, UINTN TrustCacheSize,
                UINT64 WindowSize, UINTN TreeSize, UINT64 out[6]) {
    KERNEL Kernel = { .Count = 2, .End = image + SIZE_2MB };
    Kernel.Segments[0].Address = image + SIZE_1MB;
    Kernel.Segments[1].Address = image;
    Kernel.Base = (subtype & 0xffffff) == 2 ? image & ~(UINT64)(BLOCK_SIZE - 1) : image;
    UINT64 TrustCacheWindowOffset, ArgsAddress, TreeAddress, RamdiskAddress, RamdiskBytes, TrustCacheAddress, PolicyAddress, Used;
    UINTN RamdiskExpandedSize = SIZE_2MB, PolicySize = 0;
    BOOLEAN KeepPacked = FALSE;
    struct { UINTN RamdiskSize; } req = {0}, *Request = &req;
    EFI_STATUS Status = ReserveStaticTrustCache(&Kernel, subtype, TrustCacheSize, &TrustCacheWindowOffset);
    if (EFI_ERROR(Status)) return Status;
#include "place-cache.inc"
    out[0] = Kernel.Base;
    out[1] = TrustCacheAddress;
    out[2] = ArgsAddress;
    out[3] = TreeAddress;
    out[4] = RamdiskAddress + RamdiskBytes;
    out[5] = Used;
    return EFI_SUCCESS;
Fail:
    return Status;
}

#define ScanMem8(p,n,v) memchr(p,v,n)
#define AsciiStrCmp strcmp
#define CompareMem memcmp
#define CopyMem memcpy
#define FreePool free
static UINT32 U32(const void *p) { UINT32 v; memcpy(&v, p, sizeof(v)); return v; }
static UINT64 U64(const void *p) { UINT64 v; memcpy(&v, p, sizeof(v)); return v; }
static void WriteUnaligned64(UINT64 *p, UINT64 v) { memcpy(p, &v, sizeof(v)); }
#include "adt-node.inc"

int transfer(UINTN TreeAddress, UINTN TreeSize, UINTN TrustCacheAddress, const void *bundle, UINTN TrustCacheSize) {
    UINTN offset = 0, ramdisk = MAX_UINTN, TrustCacheOffset = MAX_UINTN, PolicyOffset = MAX_UINTN, seed = MAX_UINTN;
    UINTN dram[2] = { MAX_UINTN, MAX_UINTN };
    UINT64 window = 0, PolicyAddress = 0;
    UINTN PolicySize = 0;
    void *Policies = NULL;
    BOOLEAN packed = FALSE;
    if (!AdtNode((const UINT8 *)TreeAddress, TreeSize, &offset, 0, 3, &ramdisk, &TrustCacheOffset,
                 &PolicyOffset, &window, &packed, dram, &seed) || offset != TreeSize || TrustCacheOffset == MAX_UINTN) return 0;
    void *TrustCaches = malloc(TrustCacheSize);
    assert(TrustCaches);
    memcpy(TrustCaches, bundle, TrustCacheSize);
#include "copy-cache.inc"
    return 1;
}

// The selected non-SPTM board keeps the mutable ADT above end_kern.
typedef UINT64 vm_offset_t;
typedef const void *DTEntry;
typedef struct { UINT64 paddr, length; } DTMemoryMapRange;
static DTMemoryMapRange range;
static UINT64 physBase, virtBase;
#define kSuccess 0
#define SecureDTIsLockedDown() 0
#define panic(...) return -1
static int SecureDTLookupEntry(DTEntry parent, const char *path, DTEntry *entry) {
    assert(!parent && !strcmp(path, "chosen/memory-map"));
    *entry = &range;
    return kSuccess;
}
static int SecureDTGetProperty(DTEntry entry, const char *key, const void **value, unsigned int *size) {
    assert(entry == &range && !strcmp(key, "TrustCache"));
    *value = &range;
    *size = sizeof(range);
    return kSuccess;
}
static vm_offset_t phystokv(UINT64 pa) { return pa - physBase + virtBase; }
#define arm_vm_page_granular_RNX(start, size, flags) do { out[0] = (start); out[1] = (size); } while (0)

int protect(UINT64 lowest, UINT64 va, UINT64 pa, UINT64 cache, UINTN size, UINT64 out[2]) {
    struct { UINT64 deviceTreeHead, deviceTreeSize; } PE_state = {0};
    vm_offset_t segLOWEST = lowest, segLOWESTRO = lowest, segEXTRADATA = 0, segSizeEXTRADATA = 0;
    vm_offset_t segTRUSTCACHE = 0, segSizeTRUSTCACHE = 0;
    range = (DTMemoryMapRange){ cache, size };
    physBase = pa;
    virtBase = va;
    out[0] = out[1] = 0;
#include "xnu-cache.inc"
    return segTRUSTCACHE == phystokv(cache) && segSizeTRUSTCACHE == size &&
           segLOWEST == segTRUSTCACHE && segLOWESTRO == segLOWEST;
}
