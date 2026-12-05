// SPDX-License-Identifier: BSD-2-Clause-Patent
// Kernel objects live for the test process. XNU supplies interrupt decoding and mapper matching.
#include <cassert>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <vector>

using UInt32 = uint32_t;
using IOItemCount = unsigned;
using vm_tag_t = int;
#define LIBKERN_RETURNS_RETAINED
#define LIBKERN_RETURNS_NOT_RETAINED
#define OSDynamicCast(T, obj) dynamic_cast<T *>(obj)
#define unexpected(x) do { x; } while (0)
#define IODTSUPPORTDEBUG 0
struct OSObject { virtual ~OSObject() = default; void release() {} };
template<class T> T *make() {
    static std::vector<std::unique_ptr<T>> objects;
    objects.emplace_back(std::make_unique<T>());
    return objects.back().get();
}
struct OSSymbol {
    std::string text;
    static const OSSymbol *withCString(const char *name) {
        static std::map<std::string, OSSymbol> names;
        auto &s = names[name]; s.text = name; return &s;
    }
};
struct OSData : OSObject {
    std::vector<UInt32> words;
    static OSData *withBytesNoCopy(void *p, size_t n) {
        auto *d = make<OSData>(); auto *w = static_cast<UInt32 *>(p);
        assert(n % 4 == 0); d->words.assign(w, w + n / 4); return d;
    }
    static OSData *withValueNoCopy(UInt32 v) { return withBytesNoCopy(&v, sizeof(v)); }
    void *getBytesNoCopy() { return words.data(); }
    size_t getLength() const { return words.size() * 4; }
};
struct IORegistryEntry : OSObject {
    std::map<std::string, OSObject *> props;
    OSObject *getProperty(const char *key) { auto it=props.find(key); return it == props.end() ? nullptr : it->second; }
    OSObject *getProperty(const OSSymbol *key) { return getProperty(key->text.c_str()); }
    OSObject *copyProperty(const OSSymbol *key) { return getProperty(key); }
    OSObject *copyProperty(const char *key) { return getProperty(key); }
    IORegistryEntry *getParentEntry(int) { return nullptr; }
    void setProperty(const OSSymbol *key, OSObject *value) { props[key->text] = value; }
    void data(const char *key, std::initializer_list<UInt32> values) {
        auto *d = make<OSData>(); d->words = values; props[key] = d;
    }
};
struct OSArray {
    std::vector<OSObject *> entries;
    void setObject(OSObject *obj) { entries.push_back(obj); }
    OSObject *getObject(unsigned i) { return i < entries.size() ? entries[i] : nullptr; }
};
static OSArray handles, entries;
static auto *gIODTPHandles = &handles, *gIODTPHandleMap = &entries;
constexpr int gIODTPlane = 0;
/* KERNEL KEYS */

/* KERNEL INTERRUPT ROUTINES */

template<class T> struct OSSharedPtr {
    T *p = nullptr;
    OSSharedPtr() = default;
    OSSharedPtr(T *obj): p(obj) {}
    operator bool() const { return p != nullptr; }
    T *get() const { return p; }
    T *operator->() const { return p; }
};
template<class T> T *OSDynamicPtrCast(OSSharedPtr<OSObject> obj) { return dynamic_cast<T *>(obj.get()); }
template<class T> T *OSDynamicPtrCast(OSObject *obj) { return dynamic_cast<T *>(obj); }
struct OSDictionary : OSObject { const OSSymbol *key; OSData *value; };
struct IOService : IORegistryEntry {
    std::string name;
    const char *getName() { return name.c_str(); }
    bool start(IOService *) { return true; }
    static OSDictionary *propertyMatching(const OSSymbol *key, OSObject *obj) {
        auto *d = make<OSDictionary>(); d->key = key; d->value = dynamic_cast<OSData *>(obj); return d;
    }
    static IOService *waitForMatchingService(OSDictionary *);
};
struct IOMapper : IOService {
    bool fIsSystem = false;
    unsigned fPageSize = 0, fAllocName = 0;
    static IOMapper *gSystem;
    bool initHardware(IOService *) { return true; }
    uint64_t getPageSize() { return 4096; }
    bool start(IOService *);
    static OSSharedPtr<IOMapper> copyMapperForDeviceWithIndex(IOService *, unsigned);
};
static std::vector<IOMapper *> published;
IOMapper *IOMapper::gSystem = nullptr;
IOService *IOService::waitForMatchingService(OSDictionary *query) {
    assert(query && query->value);
    for (auto *m : published) {
        auto *d = dynamic_cast<OSData *>(m->getProperty(query->key));
        if (d && d->words == query->value->words) return m;
    }
    return nullptr;
}
struct MapperLock { void lock() { assert(false); } void wakeup(void *) {} void unlock() {} };
static MapperLock sMapperLock;
constexpr int MACH_ZONE_NAME_MAX_LEN = 256, KMOD_MAX_NAME = 64, kernel_map = 0;
static int IOMemoryTag(int) { return 1; }
static unsigned vm_tag_get_kext(int, char *, int) { return 0; }
static unsigned kern_allocation_name_allocate(const char *, unsigned) { return 1; }
#define super IOService
/* KERNEL MAPPER ROUTINES */
#undef super

int main() {
    std::map<std::string, IOService> devices;
    /* FAT PROPERTIES */
    for (auto &[name, dev] : devices) { dev.name = name; AddPHandle(&dev); }
    unsigned interrupts = 0, consumers = 0;
    for (auto &[name, dev] : devices) {
        auto *raw = dynamic_cast<OSData *>(dev.getProperty("interrupts"));
        if (!raw) continue;
        size_t at = 0;
        for (unsigned index = 0; at < raw->words.size(); ++index) {
            OSData *spec = nullptr; const OSSymbol *controller = nullptr;
            UInt32 step = IODTMapOneInterrupt(&dev, raw->words.data() + at, index, &spec, &controller);
            assert(step == 3 && at + step <= raw->words.size());
            assert(spec->getLength() == 12 && !memcmp(spec->getBytesNoCopy(), raw->words.data()+at, 12));
            assert(controller == IODTInterruptControllerName(&devices.at("intc")));
            at += step; ++interrupts;
        }
    }
    IOMapper qup, sensor;
    assert(qup.start(&devices.at("qup1-dma")) && sensor.start(&devices.at("adsp-sensor-dma")));
    published = {&sensor, &qup};
    for (auto &[name, dev] : devices) {
        if (!dev.getProperty("iommu-parent")) continue;
        assert(IOMapper::copyMapperForDeviceWithIndex(&dev, 0).get() == &qup);
        assert(!IOMapper::copyMapperForDeviceWithIndex(&dev, 1));
        ++consumers;
    }
    IOService client;
    client.props["iommu-parent"] = devices.at("adsp-sensor-dma").getProperty("AAPL,phandle");
    assert(IOMapper::copyMapperForDeviceWithIndex(&client, 0).get() == &sensor);
    assert(interrupts == 120 && consumers == 5 && !IOMapper::gSystem);
    std::printf("PASS: Darwin 24 decoded %u GIC interrupt specifiers and resolved %u QUP1 clients and the separate sensor mapper\n", interrupts, consumers);
}
