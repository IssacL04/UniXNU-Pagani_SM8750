// SPDX-License-Identifier: BSD-2-Clause-Patent
// Test the board's class registration with the selected XNU cast routines.
// The host supplies kext loading, the registry transaction and allocation.
#include <atomic>
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

using OSReturn = int;
enum { kOSReturnSuccess, kOSKextExcludeNone = 0 };
struct OSKext;
struct OSMetaClass;
struct OSMetaClassBase {
    virtual ~OSMetaClassBase() = default;
    virtual const OSMetaClass *getMetaClass() const = 0;
    OSMetaClassBase *metaCast(const OSMetaClass *) const;
    static OSMetaClassBase *safeMetaCast(const OSMetaClassBase *, const OSMetaClass *);
};
struct OSObject : OSMetaClassBase {};
template <class T> struct Ref {
    T *value;
    T *get() const { return value; }
    explicit operator bool() const { return value != nullptr; }
};
struct OSSymbol {
    std::string name;
    static Ref<OSSymbol> withCStringNoCopy(const char *text) {
        static std::map<std::string, OSSymbol> symbols;
        auto &key = symbols[text]; key.name = text; return {&key};
    }
};
static std::recursive_mutex loaderLock;
static auto *sKextLock = &loaderLock;
static thread_local unsigned depth;
static void IORecursiveLockLock(std::recursive_mutex *l) { l->lock(); ++depth; }
static void IORecursiveLockUnlock(std::recursive_mutex *l) { --depth; l->unlock(); }
static bool available, failBegin, failCommit, nestedLoad, inTransaction;
static unsigned commits, pins, begins;
static std::map<std::string, OSMetaClass *> registry;
static OSMetaClass *staged;
struct StalledData {
    OSMetaClass **classes;
    unsigned result, capacity, count;
    const char *kextIdentifier;
};
static StalledData *sStalled;
static std::mutex classLock, *sStalledClassesLock = &classLock;
constexpr unsigned kKModCapacityIncrement = 32;
static void IOLockLock(std::mutex *lock) {
    assert(depth && !inTransaction);
    lock->lock(); inTransaction = true;
}
static void IOLockUnlock(std::mutex *lock) {
    assert(inTransaction);
    inTransaction = false; lock->unlock();
}
#define kalloc_type(T, flags) new T{}
#define kalloc_type_tag(T, n, flags, tag) (failBegin ? nullptr : new T[n]{})
#define kfree_type(T, p) do { delete (p); (p) = nullptr; } while (0)
#define OSMETA_ACCUMSIZE(bytes) do {} while (0)
struct OSMetaClass {
    std::string name;
    const OSMetaClass *superClassLink;
    unsigned size;
    OSKext *owner = nullptr;
    mutable std::atomic<unsigned> instances{};
    OSMetaClass(const char *n, const OSMetaClass *p, unsigned s) : name(n), superClassLink(p), size(s) {
        if (inTransaction) { assert(!staged); ++begins; staged = this; }
    }
    virtual OSObject *alloc() const { return nullptr; }
    virtual ~OSMetaClass() = default;
    unsigned getClassSize() const { return size; }
    OSKext *getKext() const { return owner; }
    const OSMetaClass *getSuperClass() const { return superClassLink; }
    void instanceConstructed() const { ++instances; }
    OSMetaClassBase *checkMetaCast(const OSMetaClassBase *) const;
    static OSMetaClass *getMetaClassWithName(OSSymbol *key) {
        assert(depth);
        auto it = registry.find(key->name); return it == registry.end() ? nullptr : it->second;
    }
    static const OSMetaClass *copyMetaClassWithName(OSSymbol *key) {
        auto *m = getMetaClassWithName(key); if (m) ++pins; return m;
    }
    void releaseMetaClass() const { assert(depth && pins); --pins; }
    static void *preModLoad(const char *id);
    static OSReturn postModLoad(void *tx) {
        assert(depth && sStalled && tx == sStalled && inTransaction && staged);
        assert(!strcmp(sStalled->kextIdentifier, "kernel"));
        assert(sStalled->capacity == kKModCapacityIncrement && !sStalled->result);
        ++commits;
        delete[] sStalled->classes; kfree_type(StalledData, sStalled);
        IOLockUnlock(sStalledClassesLock);
        if (!failCommit) registry[staged->name] = staged;
        staged = nullptr;
        return failCommit ? 1 : 0;
    }
};
struct IOService : OSObject {
    static OSMetaClass *metaClass;
    const OSMetaClass *getMetaClass() const override { return metaClass; }
};
static OSMetaClass service("IOService", nullptr, sizeof(IOService));
OSMetaClass *IOService::metaClass = &service;

static struct { const char *name = "kernel"; } g_kernel_kmod_info;
extern "C" const OSMetaClass *pagani_ufs_register_block_class(unsigned, const OSMetaClass *(*)(const OSMetaClass *));
static const OSMetaClass *constructWindowClass(const OSMetaClass *);
struct OSKext {
    static OSReturn loadKextWithIdentifier(const char *name, bool defer, bool, int start, int match) {
        assert(depth && !strcmp(name,"com.apple.iokit.IOStorageFamily") && !defer && !start && !match);
        if (nestedLoad) {
            nestedLoad = false;
            assert(!pagani_ufs_register_block_class(144, constructWindowClass));
        }
        return available ? 0 : 1;
    }
    static Ref<OSKext> lookupKextWithIdentifier(const char *) {
        static OSKext family; return {&family};
    }
};
static OSMetaClass donor("IOBlockStorageDevice", &service, 144);
extern "C" const OSMetaClass *pagani_ufs_storage_parent();
struct IOBlockStorageDevice : IOService {
    explicit IOBlockStorageDevice(const OSMetaClass *) {}
    const OSMetaClass *getMetaClass() const override { return pagani_ufs_storage_parent(); }
    virtual unsigned blockSize() const = 0;
    char publicFields[144 - sizeof(IOService)];
};
static_assert(sizeof(IOBlockStorageDevice) == 144);
struct NativeUfsBlock : IOBlockStorageDevice {
    struct MetaClass : OSMetaClass { MetaClass(); OSObject *alloc() const override; };
    NativeUfsBlock();
    ~NativeUfsBlock() override;
    const OSMetaClass *getMetaClass() const override;
    unsigned blockSize() const override { return 512; }
};
#define OSDefineOperatorMethods(Class)

/* XNU CAST ROUTINES */
/* XNU STORAGE REGISTRATION */
/* PAGANI WINDOW REGISTRATION */

int main(int argc, char **argv) {
    assert(argc == 2);
    available = true;
    donor.owner = OSKext::lookupKextWithIdentifier("").get();
    registry[donor.name] = &donor;
    IOService unrelated;
    assert(!castWindowBlock(&unrelated));
    if (!strcmp(argv[1],"fail-commit")) {
        failCommit = true; assert(!allocateWindowBlock());
        failCommit = false; assert(!allocateWindowBlock());
        assert(commits == 1 && pins == 1 && !castWindowBlock(&unrelated));
        return 0;
    }
    if (!strcmp(argv[1],"retry")) {
        auto *owner = std::exchange(donor.owner, nullptr);
        assert(!allocateWindowBlock()); donor.owner = owner;
        donor.superClassLink = nullptr; assert(!allocateWindowBlock()); donor.superClassLink = &service;
        ++donor.size; assert(!allocateWindowBlock()); --donor.size;
        available = false; assert(!allocateWindowBlock()); available = true;
        registry.erase(donor.name); assert(!allocateWindowBlock()); registry[donor.name] = &donor;
        registry["NativeUfsBlock"] = &service;
        assert(!allocateWindowBlock()); registry.erase("NativeUfsBlock");
        failBegin = true; assert(!allocateWindowBlock()); failBegin = false;
        assert(!pins && !commits);
    }
    nestedLoad = true;
    std::vector<std::thread> callers;
    for (unsigned i = 0; i < 8; ++i) callers.emplace_back([] {
        auto *dev = allocateWindowBlock(); assert(dev);
        const auto *meta = dev->getMetaClass();
        assert(meta->getSuperClass() == &donor && pagani_ufs_storage_parent() == &donor);
        assert(castWindowBlock(dev) == dev);
        auto *asBase = static_cast<IOBlockStorageDevice *>(OSMetaClassBase::safeMetaCast(dev, &donor));
        assert(asBase == dev && asBase->blockSize() == 512);
        delete dev;
    });
    for (auto &t : callers) t.join();
    assert(!castWindowBlock(&unrelated));
    assert(commits == 1 && begins == 1 && pins == 1 && !nestedLoad);
    assert(registry.size() == 2 && registry.at("NativeUfsBlock")->instances == 8);
}
