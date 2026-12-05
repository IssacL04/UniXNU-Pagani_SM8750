// SPDX-License-Identifier: BSD-2-Clause-Patent
// The test inserts the selected ArmCpu routines below, then feeds them the IRQ
// specifiers read back from the board payload. Only XNU locks and GIC MMIO are modeled.
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <mutex>
#include <thread>
#include <vector>
#include <iterator>
#include <condition_variable>
#include "ArmCpuSpiGate.h"

using IOInterruptState = unsigned;
using IOSimpleLock = std::mutex;
using IOReturn = int;
enum {kIOReturnSuccess, kIOReturnNotReady, kIOReturnUnsupported, kIOReturnBadArgument,
      kIOReturnTimeout, kIOReturnExclusiveAccess};
static IOSimpleLock lock;
static IOSimpleLock *gSpiLock = &lock;
static auto IOSimpleLockLockDisableInterrupt(IOSimpleLock *l) { l->lock(); return 0; }
static void IOSimpleLockUnlockEnableInterrupt(IOSimpleLock *l, unsigned) { l->unlock(); }
struct OSData {
    std::vector<unsigned char> bytes;
    const void *getBytesNoCopy() { return bytes.data(); }
    unsigned getLength() { return bytes.size(); }
    bool isEqualTo(const void *p, size_t n) { return n == bytes.size() && !memcmp(bytes.data(), p, n); }
    bool isEqualTo(OSData *other) { return other && bytes == other->bytes; }
    void set(uint32_t v) { bytes.resize(4); memcpy(bytes.data(), &v, 4); }
};
#define OSDynamicCast(type, obj) (obj)
struct IORegistryEntry {
    OSData parent, interrupts, phandle, width;
    static IORegistryEntry *fromPath(const char *);
    OSData *getProperty(const char *s) {
        if (!strcmp(s, "interrupts")) return &interrupts;
        if (!strcmp(s, "interrupt-parent")) return &parent;
        if (!strcmp(s, "phandle")) return &phandle;
        assert(!strcmp(s, "#interrupt-cells")); return &width;
    }
    void release() {}
};
static IORegistryEntry gic;
static bool present = true;
IORegistryEntry *IORegistryEntry::fromPath(const char *s) {
    assert(!strcmp(s,"IODeviceTree:/arm-io/intc")); return present ? &gic : nullptr;
}

alignas(8) static unsigned char regs[0x10000];
static uintptr_t gDist = reinterpret_cast<uintptr_t>(regs);
static uint64_t gBootAffinity = 0x120100;
static unsigned armcpu_gic_ready, armcpu_irq_phase, armcpu_spi_unhandled_id;
static uint64_t armcpu_spi_unhandled;
constexpr unsigned ARMCPU_SMP_SLOTS = 8, kIpiSpiBase = 1008;
static bool gSpiIpi = true;
static unsigned *reg(unsigned off) { assert(off % 4 == 0 && off < sizeof(regs)); return reinterpret_cast<unsigned *>(regs + off); }
static uint32_t read32(uintptr_t, unsigned off) { return __atomic_load_n(reg(off), __ATOMIC_RELAXED); }
static void write32(uintptr_t, unsigned off, uint32_t v) {
    if (off >= 0x180 && off < 0x200) __atomic_fetch_and(reg(off - 0x80), ~v, __ATOMIC_RELAXED);
    else if (off >= 0x100 && off < 0x180) __atomic_fetch_or(reg(off), v, __ATOMIC_RELAXED);
    else __atomic_store_n(reg(off), v, __ATOMIC_RELAXED);
}
static bool failRwp, holdRwp, entered;
static std::mutex waitLock;
static std::condition_variable cv;
static bool waitClear(uintptr_t, unsigned off, uint32_t mask) {
    assert(!off && mask == (1u << 31));
    std::unique_lock<std::mutex> guard(waitLock);
    entered = true;
    cv.notify_all();
    cv.wait(guard, [] { return !holdRwp; });
    return !failRwp;
}

/* PRODUCTION ROUTINES */

static void hit(void *ctx) { static_cast<std::atomic<unsigned> *>(ctx)->fetch_add(1); }
static OSData fromFile(const char *file) {
    std::ifstream f(file,std::ios::binary);
    assert(f);
    return {{std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>()}};
}
int main(int argc, char **argv) {
    assert(argc == 5);
    IORegistryEntry nub;
    gic.phandle = fromFile(argv[1]); gic.width.set(3);
    nub.parent = fromFile(argv[2]); nub.interrupts = fromFile(argv[3]);
    IORegistryEntry ipcc;
    ipcc.parent = nub.parent; ipcc.interrupts = fromFile(argv[4]);
    unsigned ipccId, id = 0;
    bool edge = true;
    assert(!armcpu_spi_resolve(&ipcc, 0, &ipccId, &edge) && ipccId == 261 && !edge);
    std::vector<unsigned> ids;
    for (unsigned i = 0; i < nub.interrupts.getLength() / 12; ++i) {
        assert(!armcpu_spi_resolve(&nub, i, &id, &edge) && !edge);
        ids.push_back(id);
    }
    assert(ids.size() == 113 && ids.front() == 97 && ids.back() == 534);
    assert(armcpu_spi_resolve(&nub, 113, &id, &edge) == kIOReturnBadArgument);
    assert(armcpu_spi_resolve(&nub, UINT32_MAX, &id, &edge) == kIOReturnBadArgument);
    auto invalid = nub;
    invalid.interrupts.bytes.pop_back();
    assert(armcpu_spi_resolve(&invalid, 0, &id, &edge) == kIOReturnBadArgument);
    invalid = nub; invalid.parent.set(0);
    assert(armcpu_spi_resolve(&invalid, 0, &id, &edge) == kIOReturnUnsupported);
    invalid.parent.set(0xbad);
    assert(armcpu_spi_resolve(&invalid, 1, &id, &edge) == kIOReturnUnsupported);
    present = false;
    assert(armcpu_spi_resolve(&nub, 0, &id, &edge) == kIOReturnNotReady);
    present = true;
    id = 0x87654321; edge = true; gic.width.set(2);
    assert(armcpu_spi_resolve(&nub, 0, &id, &edge) == kIOReturnUnsupported);
    assert(id == 0x87654321 && edge);
    gic.width.set(3);
    for (auto cells : {std::vector<unsigned>{1, 1, 4}, {0, 988, 4}, {0, 65, 2}}) {
        invalid = nub; memcpy(invalid.interrupts.bytes.data(),cells.data(),12);
        assert(armcpu_spi_resolve(&invalid, 0, &id, &edge) == kIOReturnUnsupported);
    }
    invalid = nub;
    uint32_t rising = 1;
    memcpy(invalid.interrupts.bytes.data()+8,&rising,4);
    assert(!armcpu_spi_resolve(&invalid,0,&id,&edge) && edge);

    std::atomic<unsigned> callbacks[130]{};
    assert(armcpu_spi_attach(97,false,hit,callbacks,nullptr,nullptr) == kIOReturnNotReady);
    armcpu_gic_ready = 1; write32(gDist,4,31);
    std::vector<std::thread> threads;
    std::atomic<bool> go{false};
    ids.push_back(ipccId);
    const unsigned captured = ids.size();
    for (unsigned line = 64; line < 80; ++line) ids.push_back(line);
    for (unsigned t=0;t<8;++t) threads.emplace_back([&,t]{
        while (!go.load()) std::this_thread::yield();
        spiIpiConfigure(gDist,t,t);
        for (unsigned i=t;i<ids.size();i+=8) {
            uint32_t readback = 0; uint64_t route = 0;
            bool rising = i >= captured && (ids[i] & 1);
            assert(!armcpu_spi_attach(ids[i],rising,hit,&callbacks[i],&readback,&route));
            assert(readback==(rising ? 0xa007u : 0xa003u) && route==gBootAffinity);
        }
    });
    go = true;
    for (auto &t : threads) t.join();
    for (unsigned i=0;i<ids.size();++i) {
        unsigned line=ids[i], bit=1u<<(line%32);
        assert(read32(gDist,0x80+(line/32)*4)&bit);
        assert(read32(gDist,0x100+(line/32)*4)&bit);
        bool rising = i >= captured && (line & 1);
        assert(bool(read32(gDist,0xc00+(line/16)*4)&(2u<<(2*(line%16)))) == rising);
        assert(dispatchPeripheralSpi(line) && callbacks[i] == 1 && armcpu_spi_count(line)==1);
        assert(armcpu_spi_attach(line,true,hit,callbacks,nullptr,nullptr)==kIOReturnExclusiveAccess);
    }
    for (unsigned i=0;i<8;++i) {
        assert(armcpu_spi_attach(kIpiSpiBase+i,false,hit,callbacks,nullptr,nullptr)==kIOReturnExclusiveAccess);
        assert(regs[0x400+kIpiSpiBase+i]==0x80);
    }
    constexpr unsigned extra = 1016;
    failRwp = true;
    assert(armcpu_spi_attach(extra,true,hit,callbacks,nullptr,nullptr)==kIOReturnTimeout && !attachedSpi(extra));
    failRwp = false; entered = false; holdRwp = true;
    std::thread claimant([&]{ assert(!armcpu_spi_attach(extra,true,hit,callbacks,nullptr,nullptr)); });
    {
        std::unique_lock<std::mutex> l(waitLock); cv.wait(l,[]{ return entered; });
    }
    assert(armcpu_spi_attach(extra,false,hit,callbacks,nullptr,nullptr)==kIOReturnExclusiveAccess);
    assert(dispatchPeripheralSpi(extra) && armcpu_spi_unhandled==1 && !armcpu_spi_count(extra));
    { std::lock_guard<std::mutex> l(waitLock); holdRwp = false; } cv.notify_all();
    claimant.join();
    assert(dispatchPeripheralSpi(extra) && armcpu_spi_count(extra)==1);
    assert(!dispatchPeripheralSpi(1020) && !dispatchPeripheralSpi(31));
    assert(armcpu_spi_attach(1020,false,hit,callbacks,nullptr,nullptr)==kIOReturnBadArgument);
    std::puts("PASS: 113 SMMU routes and IPCC, eight concurrent registration workers, duplicate claim, timeout, pending IRQ, IPI and dispatch");
}
