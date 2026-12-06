// SPDX-License-Identifier: BSD-2-Clause-Patent
// Run the assembled DarwinBoot and Darwin 24 sources with host memory and a mock EFI RNG.
#include <Uefi.h>
#include <Protocol/Rng.h>
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "BootArgs.h"
#include "WindowSize.h"

#define ScanMem8(p,n,v) memchr(p,v,n)
#define AsciiStrCmp strcmp
#define CompareMem memcmp
#define CopyMem memcpy
#define ZeroMem(p,n) memset(p,0,n)
static BOOLEAN IsZeroBuffer(const UINT8 *p, UINTN n) {
    for (UINTN i = 0; i < n; ++i) if (p[i]) return FALSE;
    return TRUE;
}
static UINT32 U32(const void *p) { UINT32 v; memcpy(&v,p,sizeof(v)); return v; }
static UINT64 U64(const void *p) { UINT64 v; memcpy(&v,p,sizeof(v)); return v; }
static void WriteUnaligned64(UINT64 *p, UINT64 v) { memcpy(p,&v,sizeof(v)); }

enum rng_mode { available, missing, partial_error, all_zero };
static enum rng_mode mode;
static UINT8 generation;
static unsigned reads;
EFI_GUID gEfiRngProtocolGuid = EFI_RNG_PROTOCOL_GUID;

static EFI_STATUS EFIAPI get_rng(EFI_RNG_PROTOCOL *self, EFI_RNG_ALGORITHM *algo, UINTN size, UINT8 *dst) {
    assert(self && !algo && size == 64);
    ++reads;
    if (mode == partial_error) {
        memset(dst, generation, size / 2);
        return EFI_DEVICE_ERROR;
    }
    for (UINTN i = 0; i < size; ++i) dst[i] = mode == all_zero ? 0 : (UINT8)(generation + i);
    return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI locate(EFI_GUID *guid, void *registration, void **interface) {
    static EFI_RNG_PROTOCOL rng = { .GetRNG = get_rng };
    assert(guid == &gEfiRngProtocolGuid && !registration);
    if (mode == missing) return EFI_NOT_FOUND;
    *interface = &rng;
    return EFI_SUCCESS;
}

static EFI_BOOT_SERVICES services = { .LocateProtocol = locate };
static EFI_BOOT_SERVICES *gBS = &services;
#include "loader-functions.inc"

EFI_STATUS handoff(void *Tree, UINTN TreeSize, UINTN TreeAddress, UINT64 Address,
                   UINT64 observed[4], int scenario, UINT8 sequence) {
    UINTN Offset = 0, RamdiskOffset = MAX_UINTN, TrustCacheOffset = MAX_UINTN, PolicyOffset = MAX_UINTN, SeedOffset = MAX_UINTN;
    UINTN DramOffsets[2] = {MAX_UINTN, MAX_UINTN}, SeedSize = 0;
    UINT8 *GeneratedSeed = NULL;
    UINT64 WindowSize = 0;
    BOOLEAN KeepPacked = FALSE;
    EFI_STATUS Status;
    DARWIN_BOOT_ARGS args = {0}, *Args = &args;
    mode = scenario;
    generation = sequence;
    reads = 0;
#include "loader-handoff.inc"
    observed[0] = Args->PhysicalBase;
    observed[1] = Args->MemorySize;
    observed[2] = Args->MemorySizeActual;
    observed[3] = reads;
    return EFI_SUCCESS;
Fail:
#include "loader-seed-cleanup.inc"
    observed[3] = reads;
    return Status;
}

// Feed the property decoded from the handed-off ADT to the real XNU seed consumer.
typedef void *DTEntry;
#define kSuccess 0
#define panic(...) abort()
static unsigned char *chosen_seed;
static unsigned int chosen_size;
static int SecureDTLookupEntry(DTEntry parent, const char *path, DTEntry *out) {
    assert(!parent && !strcmp(path, "/chosen"));
    *out = chosen_seed;
    return kSuccess;
}
static int SecureDTGetProperty(DTEntry node, const char *key, const void **value, unsigned int *size) {
    assert(node == chosen_seed && !strcmp(key, "random-seed"));
    *value = chosen_seed;
    *size = chosen_size;
    return kSuccess;
}
#define OPENSSL_API_COMPAT 0x10100000L
#include <openssl/sha.h>
struct ccdigest_info;
#define ccdigest_di_decl(di,c) SHA256_CTX c[1]
#define ccdigest_init(di,c) ((void)(di), SHA256_Init(c))
#define ccdigest_update(di,c,n,p) SHA256_Update(c,p,n)
#define ccdigest_copy_state(di,dst,src) memcpy(dst,src,sizeof(*src))
#define ccdigest_final(di,c,dst) SHA256_Final(dst,c)
#define ccdigest_di_clear(di,c) memset(c,0,sizeof(*c))
#define cc_clear(n,p) memset(p,0,n)
#include "xnu-bootseed.inc"

void consume_seed(unsigned char *seed, unsigned int length, unsigned char observed[64]) {
    chosen_seed = seed;
    chosen_size = length;
    bootseed_init_bootloader(NULL, observed);
}
