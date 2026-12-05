// SPDX-License-Identifier: BSD-2-Clause-Patent
// The selected XNU, ArmCpu and ADSP routines consume specifiers read from the
// board payload. The host supplies registry storage, locks and peripheral MMIO.
#include <atomic>
#include <chrono>
#include <string>
#include <map>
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
#include "AdspCore.h"
#include "AdspUtil.h"

using IOInterruptState = unsigned;
using IOSimpleLock = std::mutex;
using IOReturn = int;
enum {kIOReturnSuccess, kIOReturnNotReady, kIOReturnUnsupported, kIOReturnBadArgument,
      kIOReturnTimeout, kIOReturnExclusiveAccess, kIOReturnNoInterrupt, kIOReturnNotPermitted, kIOReturnNoMemory, kIOReturnNoResources, kIOReturnNotFound};
static IOSimpleLock lock;
static IOSimpleLock *gSpiLock = &lock;
static auto IOSimpleLockLockDisableInterrupt(IOSimpleLock *l) { l->lock(); return 0; }
static void IOSimpleLockUnlockEnableInterrupt(IOSimpleLock *l, unsigned) { l->unlock(); }
#define VERSION_MAJOR 24
#define OSDeclareDefaultStructors(T)
#define OSDefineMetaClassAndStructors(T, P)
#define OSSafeReleaseNULL(x) do { if (x) (x)->release(); (x) = nullptr; } while (0)
#define OSDynamicCast(T, obj) dynamic_cast<T *>(obj)
struct OSObject { virtual ~OSObject() = default; void release() const {} };
struct OSSymbol : OSObject {
    std::string text;
    static OSSymbol *withCString(const char *name) {
        static std::map<std::string, OSSymbol> symbols;
        auto &s = symbols[name]; s.text = name; return &s;
    }
};
struct OSArray : OSObject {
    std::vector<OSObject *> values;
    unsigned getCount() { return values.size(); }
    OSObject *getObject(unsigned i) { return i < values.size() ? values[i] : nullptr; }
};
struct OSData : OSObject {
    std::vector<unsigned char> bytes;
    const void *getBytesNoCopy() { return bytes.data(); }
    unsigned getLength() { return bytes.size(); }
    bool isEqualTo(const void *p, size_t n) { return n == bytes.size() && !memcmp(bytes.data(), p, n); }
    bool isEqualTo(OSData *other) { return other && bytes == other->bytes; }
    void set(uint32_t v) { bytes.resize(4); memcpy(bytes.data(), &v, 4); }
};
struct IORegistryEntry : OSObject {
    OSData parent, interrupts, phandle, width;
    static IORegistryEntry *fromPath(const char *);
    OSData *getProperty(const char *s) {
        if (!strcmp(s, "interrupts")) return &interrupts;
        if (!strcmp(s, "interrupt-parent")) return &parent;
        if (!strcmp(s, "phandle") || !strcmp(s, "AAPL,phandle")) return &phandle;
        assert(!strcmp(s, "#interrupt-cells")); return &width;
    }
    void release() {}
};
static IORegistryEntry gic;
static IORegistryEntry *mailboxEntry;
static bool present = true;
IORegistryEntry *IORegistryEntry::fromPath(const char *s) {
    if (!strcmp(s,"IODeviceTree:/arm-io/ipcc")) return mailboxEntry;
    assert(!strcmp(s,"IODeviceTree:/arm-io/intc")); return present ? &gic : nullptr;
}

using UInt32 = uint32_t;
static const char *gIODTPHandleKey = "AAPL,phandle";
static bool GetUInt32(IORegistryEntry *entry, const char *key, unsigned *out) {
    auto *d = entry->getProperty(key);
    if (!d || d->getLength() != 4) return false;
    memcpy(out, d->getBytesNoCopy(), 4); return true;
}
/* KERNEL CONTROLLER NAME */

struct IOService;
struct IOInterruptController;
struct IOInterruptSource { IOInterruptController *interruptController; OSData *vectorData; };
struct IOInterruptSourcePrivate { void *vectorBlock; };
using IOInterruptHandler = void (*)(void *, void *, void *, int);
using IOInterruptAction = void (*)(OSObject *, void *, IOService *, int);
static auto *gIOInterruptControllersKey = OSSymbol::withCString("IOInterruptControllers");
static auto *gIOInterruptSpecifiersKey = OSSymbol::withCString("IOInterruptSpecifiers");
enum {kIOInterruptTypeEdge = 0, kIOInterruptTypeLevel = 1};
static thread_local bool atIrq;
static bool ml_at_interrupt_context() { return atIrq; }
static void IOSleep(unsigned ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }
struct Platform {
    std::map<std::string, IOInterruptController *> names;
    IOReturn registerInterruptController(OSSymbol *name, IOInterruptController *c) { names[name->text] = c; return kIOReturnSuccess; }
    IOInterruptController *lookUpInterruptController(OSSymbol *name) {
        auto it = names.find(name->text); return it == names.end() ? nullptr : it->second;
    }
};
static Platform platform;
struct IOService : IORegistryEntry {
    static OSSymbol *serviceMatching(const char *name) { return OSSymbol::withCString(name); }
    static IOService *waitForMatchingService(OSSymbol *, uint64_t);
    OSArray controllers, specs;
    int _numInterruptSources = 0;
    IOInterruptSource *_interruptSources = nullptr;
    struct Private { IOInterruptSourcePrivate *interruptSourcesPrivate = nullptr; } storage, *reserved = &storage;
    ~IOService() { delete[] _interruptSources; delete[] storage.interruptSourcesPrivate; }
    Platform *getPlatform() { return &platform; }
    OSObject *getProperty(OSSymbol *name) { return name == gIOInterruptControllersKey ? &controllers : &specs; }
    IOReturn resolveInterrupt(IOService *, int);
    IOReturn lookupInterrupt(int, bool, IOInterruptController **);
    IOReturn registerInterrupt(int, OSObject *, IOInterruptAction, void * = nullptr);
    IOReturn unregisterInterrupt(int);
    IOReturn getInterruptType(int, int *);
    IOReturn enableInterrupt(int);
    IOReturn disableInterrupt(int);
    IOReturn causeInterrupt(int);
};
struct IOInterruptController : IOService {
    bool init() { return true; }
    bool start(IOService *) { return true; }
    bool attach(IOService *) { return true; }
    void registerService() {}
    void stop(IOService *) {}
    void detach(IOService *) {}
    virtual IOReturn registerInterrupt(IOService *, int, void *, IOInterruptHandler, void *) = 0;
    virtual IOReturn unregisterInterrupt(IOService *, int) = 0;
    virtual IOReturn enableInterrupt(IOService *, int) = 0;
    virtual IOReturn disableInterrupt(IOService *, int) = 0;
    virtual IOReturn getInterruptType(IOService *, int, int *) = 0;
    virtual IOReturn causeInterrupt(IOService *, int) = 0;
};
IOService *IOService::waitForMatchingService(OSSymbol *name, uint64_t ns) {
    assert(name->text == "PaganiGicInterruptController" && ns <= 10000000000ULL);
    return platform.names.empty() ? nullptr : platform.names.begin()->second;
}
#define IONewZero(T, n) new T[n]{}
#define IODelete(p, T, n) delete[] (p)
#define Block_release(b) assert(!(b))
/* KERNEL SERVICE ROUTINES */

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
    else if (off >= 0x280 && off < 0x300) __atomic_fetch_and(reg(off - 0x80), ~v, __ATOMIC_RELAXED);
    else if (off >= 0x200 && off < 0x280) __atomic_fetch_or(reg(off), v, __ATOMIC_RELAXED);
    else __atomic_store_n(reg(off), v, __ATOMIC_RELAXED);
}
static bool failRwp, holdRwp, entered;
static std::mutex waitLock;
static std::condition_variable cv;
static bool waitClear(uintptr_t, unsigned off, uint32_t mask) {
    if (off >= 0x300 && off < 0x380) return !(read32(gDist, off) & mask);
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
    OSData data;
    data.bytes.assign(std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>());
    return data;
}
struct Action : OSObject {
    IOService *nub = nullptr;
    int source = -1;
    std::atomic<unsigned> hits{};
    std::atomic<bool> hold{}, maskSelf{};
};

static void clientIrq(OSObject *target, void *refCon, IOService *nub, int source) {
    auto *a = static_cast<Action *>(target);
    assert(refCon == &a->hits && a->nub == nub && a->source == source);
    if (a->maskSelf) {
        assert(!nub->disableInterrupt(source));
        assert(nub->unregisterInterrupt(source) == kIOReturnNotPermitted);
    }
    ++a->hits;
    while (a->hold) std::this_thread::yield();
}

static void irq(unsigned id) {
    atIrq = true;
    assert(dispatchPeripheralSpi(id));
    atIrq = false;
}

namespace adsp {
#define PAGANI_ADSP_DARWIN24 1
/* ADSP REGISTER CONSTANTS */
static IOService *gIpccNub;
static PaganiAdspCore core, *gCore = &core;
static uint32_t gIrqAttached, gIrqOff, gIrqStorms, gIrqInWindow, events;
static uint64_t gIrqWindow;
static uint64_t mach_absolute_time() { return 100; }
static void nanoseconds_to_absolutetime(uint64_t ns, uint64_t *out) { *out = ns; }
static void wake(uint32_t bits) { events |= bits; }
static void trace(const char *) {}
struct Mailbox {
    unsigned enabled = 0, clears = 0;
    uint32_t pending = kIpccNone;
    bool storm = false;
} gIpcc;
static uint32_t rd(Mailbox &m, unsigned off) { assert(off == kIpccRecvId); return m.pending; }
static void wr(Mailbox &m, unsigned off, uint32_t value) {
    assert((value >> 16) == PaganiAdspIpccClientLpass);
    unsigned bit = 1u << (value & 0xffff);
    if (off == kIpccRecvEnable) m.enabled |= bit;
    else if (off == kIpccRecvDisable) m.enabled &= ~bit;
    else {
        assert(off == kIpccRecvClear && m.pending == value);
        if (!m.storm) m.pending = kIpccNone;
        ++m.clears;
    }
}
/* ADSP DOORBELL ROUTINES */

static void exercise(IOService &nub, IORegistryEntry &ipcc) {
    nub.parent = ipcc.parent;
    nub.interrupts = ipcc.interrupts;
    mailboxEntry = &nub;
    nub.parent.set(0xbad);
    assert(opDoorbells(nullptr) == -19 && !gIpcc.enabled && !gIpccNub);
    nub.parent = ipcc.parent;
    assert(!opDoorbells(nullptr) && gIpcc.enabled == 5 && gIpccNub == &nub);
    gIpcc.pending = PaganiAdspIpccClientLpass << 16 | PaganiAdspSignalSmp2p;
    irq(kIpccIntid);
    assert(events == PaganiAdspEvSmp2p && gIpcc.clears == 1 && gCore->status.ipcc_interrupts == 1);
    events = 0;
    gIpcc.storm = true;
    gIpcc.pending = PaganiAdspIpccClientLpass << 16 | PaganiAdspSignalGlink;
    irq(kIpccIntid);
    assert(events == (PaganiAdspEvPoll | PaganiAdspEvGlink) && gIrqOff && gIrqStorms == 1);
    irq(kIpccIntid); assert(gCore->status.ipcc_interrupts == 2);
    failRwp = true;
    quietDoorbells(); assert(!gIpcc.enabled && !gIrqAttached && gIpccNub);
    assert(opDoorbells(nullptr) == -19 && gIpccNub);
    failRwp = false;
    gIpcc.storm = false;
    assert(!opDoorbells(nullptr) && !gIrqOff && gIrqAttached);
    events = 0; irq(kIpccIntid); assert(events == PaganiAdspEvGlink);
    quietDoorbells(); assert(!gIpccNub && !gIpcc.enabled);
    mailboxEntry = nullptr;
    std::puts("PASS: actual ADSP mailbox handler acknowledges LPASS signals, masks a storm and re-registers after failed teardown");
}
}

static void exerciseNative(IORegistryEntry &smmu, IORegistryEntry &ipcc, OSData others) {
    IOService boot, nubs[8], duplicate;
    OSData saved = gic.phandle;
    gic.phandle.set(0);
    assert(!publishGicController(&boot) && platform.names.empty());
    gic.phandle = saved;
    assert(publishGicController(&boot));
    auto *name = IODTInterruptControllerName(&gic);
    assert(platform.names.size() == 1 && platform.lookUpInterruptController(const_cast<OSSymbol *>(name)));
    Action actions[120];
    OSData specs[120];
    unsigned ids[120], used = 0;
    auto bind = [&](IOService &nub, OSData &spec) {
        nub.controllers.values.push_back(const_cast<OSSymbol *>(name));
        nub.specs.values.push_back(&spec);
    };
    auto prepare = [&](unsigned client, OSData &data, unsigned pos) {
        assert(used < 120 && pos + 12 <= data.getLength());
        auto &d = specs[used]; d.bytes.assign(data.bytes.begin()+pos, data.bytes.begin()+pos+12);
        auto &a = actions[used]; a.nub = &nubs[client]; a.source = a.nub->specs.getCount();
        uint32_t cells[3]; memcpy(cells,d.getBytesNoCopy(),12); ids[used++] = 32+cells[1];
        bind(*a.nub,d);
    };
    for (unsigned i = 0; i < 113; ++i) prepare(0,smmu.interrupts,i*12);
    prepare(1,ipcc.interrupts,0);
    assert(others.getLength()==6*12);
    for (unsigned i = 0; i < 6; ++i) prepare(2+i,others,i*12);
    for (unsigned i = 0; i < used; ++i) {
        auto &a = actions[i];
        int type = -1;
        unsigned line = ids[i], bit = 1u << (line%32);
        unsigned trigger; memcpy(&trigger,specs[i].bytes.data()+8,4);
        assert(!a.nub->getInterruptType(a.source,&type) && type==(trigger==1?kIOInterruptTypeEdge:kIOInterruptTypeLevel));
        assert(!a.nub->registerInterrupt(a.source,&a,clientIrq,&a.hits));
        assert(!(read32(gDist,0x100+4*(line/32))&bit));
        irq(line); assert(!a.hits);
        assert(!a.nub->enableInterrupt(a.source) && (read32(gDist,0x100+4*(line/32))&bit));
        assert(!a.nub->causeInterrupt(a.source) && (read32(gDist,0x200+4*(line/32))&bit));
        irq(line); assert(a.hits==1);
    }
    auto &a=actions[113];
    assert(ids[113]==261);
    bind(duplicate,specs[113]);
    assert(duplicate.registerInterrupt(0,&a,clientIrq,&a.hits)==kIOReturnExclusiveAccess);
    assert(duplicate.disableInterrupt(0)==kIOReturnNoInterrupt);
    assert(duplicate.causeInterrupt(0)==kIOReturnNoInterrupt);
    assert(duplicate.unregisterInterrupt(0)==kIOReturnNoInterrupt);
    assert(armcpu_spi_attach(261,false,hit,nullptr,nullptr,nullptr)==kIOReturnExclusiveAccess);
    a.maskSelf=true; irq(261); assert(a.hits==2); irq(261); assert(a.hits==2);
    a.maskSelf=false;
    assert(!a.nub->enableInterrupt(0));
    a.hold=true;
    std::thread running([] { irq(261); });
    while (a.hits != 3) std::this_thread::yield();
    std::atomic<bool> returned{};
    std::thread drain([&] { assert(!a.nub->disableInterrupt(0)); returned=true; });
    const uint32_t bit=1u<<(261%32), word=4*(261/32);
    while (read32(gDist,0x100+word)&bit) std::this_thread::yield();
    assert(!returned); a.hold=false; running.join(); drain.join();
    assert(returned);
    assert(!a.nub->enableInterrupt(0));
    a.hold=true;
    std::thread active([] { irq(261); });
    while (a.hits != 4) std::this_thread::yield();
    std::thread detach([&] { assert(!a.nub->unregisterInterrupt(0)); });
    while (read32(gDist,0x100+word)&bit) std::this_thread::yield();
    assert(duplicate.registerInterrupt(0,&a,clientIrq,&a.hits)==kIOReturnExclusiveAccess);
    assert(a.nub->enableInterrupt(0)==kIOReturnNoInterrupt);
    a.hold=false; active.join(); detach.join();
    assert(!(read32(gDist,0x200+word)&bit));
    a.nub=&duplicate;
    assert(!duplicate.registerInterrupt(0,&a,clientIrq,&a.hits));
    assert(!duplicate.enableInterrupt(0)); irq(261); assert(a.hits==5);
    // Keep ownership when a previously acknowledged line has not reached EOI.
    write32(gDist,0x300+word,bit);
    assert(duplicate.unregisterInterrupt(0)==kIOReturnTimeout);
    assert(nubs[1].registerInterrupt(0,&a,clientIrq,&a.hits)==kIOReturnExclusiveAccess);
    write32(gDist,0x300+word,0);
    failRwp=true; assert(duplicate.unregisterInterrupt(0)==kIOReturnTimeout);
    failRwp=false; assert(!duplicate.unregisterInterrupt(0));
    for (unsigned i=0;i<used;++i) if (i!=113) assert(!actions[i].nub->unregisterInterrupt(actions[i].source));
    adsp::exercise(nubs[1],ipcc);
    int type=-1;
    assert(nubs[0].getInterruptType(113,&type)==kIOReturnNoInterrupt);
    assert(nubs[0].getInterruptType(-1,&type)==kIOReturnNoInterrupt);
    assert(nubs[0].getInterruptType(0,nullptr)==kIOReturnBadArgument);
    assert(nubs[0].registerInterrupt(0,&a,nullptr)==kIOReturnBadArgument);
    specs[0].bytes.pop_back(); assert(nubs[0].getInterruptType(0,&type)==kIOReturnBadArgument);
    IOService probe;
    OSData artificial;
    uint32_t cells[] = {0, 600, 1};
    auto changeSpec = [&] {
        artificial.bytes.resize(sizeof(cells));
        memcpy(artificial.bytes.data(), cells, sizeof(cells));
    };
    changeSpec();
    bind(probe, artificial);
    assert(!probe.getInterruptType(0, &type) && type == kIOInterruptTypeEdge);
    a.nub = &probe;
    write32(gDist, 4, 3); // synthetic distributor implementing only INTIDs 0..127
    assert(probe.registerInterrupt(0, &a, clientIrq, &a.hits) == kIOReturnBadArgument);
    write32(gDist, 4, 31);
    assert(!probe.registerInterrupt(0, &a, clientIrq, &a.hits));
    assert(read32(gDist, 0xc00 + (632/16)*4) & (2u << ((632%16)*2)));
    assert(!probe.unregisterInterrupt(0));
    cells[1] = kIpiSpiBase - 32; changeSpec();
    assert(probe.registerInterrupt(0, &a, clientIrq, &a.hits) == kIOReturnExclusiveAccess);
    cells[0] = 1; changeSpec();
    assert(probe.getInterruptType(0, &type) == kIOReturnUnsupported);
    delete platform.names.begin()->second; platform.names.clear();
    std::puts("PASS: XNU IOService lookup and named GIC delivery on 120 FAT routes, disable in callback, concurrent teardown, stale active/pending and owner reuse");
}

int main(int argc, char **argv) {
    assert(argc == 6);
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
    exerciseNative(nub,ipcc,fromFile(argv[5]));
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
