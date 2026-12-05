// Host dependencies for the selected XNU CHRP reader and platform registry checks.
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <string_view>
#include <vector>

using IOReturn = int;
using IOByteCount = size_t;
enum { kIOReturnSuccess, kIOReturnError, kIOReturnInvalid };
#define require(condition, label) do { if (!(condition)) goto label; } while (0)
#define DEBUG_INFO(...) ((void)0)
#define DEBUG_ALWAYS(...) ((void)0)
#define IOFreeData(p, size) std::free(p)
#define IONewData(type, size) static_cast<type *>(std::malloc(size))
#define panic(...) std::abort()

#include "chrp-format.inc"
struct OSDictionary {
    static OSDictionary *withCapacity(unsigned) { static OSDictionary dict; return &dict; }
};
struct IONVRAMCHRPHandler {
    uint32_t _bankSize{}, _generation{}, _commonPartitionOffset{}, _commonPartitionSize{0x800};
    uint32_t _systemPartitionOffset{}, _systemPartitionSize{};
    uint8_t *_nvramImage{};
    NVRAMVersion _version{};
    OSDictionary *_varDict{};
    ~IONVRAMCHRPHandler() { std::free(_nvramImage); }
    IOReturn unserializeImage(const uint8_t *, IOByteCount);
};
#include "chrp-read.inc"

enum { gIOServicePlane, gIODTPlane };
struct IORegistryEntry {
    virtual ~IORegistryEntry() = default;
    IORegistryEntry *common{};
    unsigned references{1};
    const char *type{"IORegistryEntry"};
    IORegistryEntry *childFromPath(const char *path, int plane) {
        assert(plane == gIOServicePlane && !std::strcmp(path, "options-common"));
        if (common) ++common->references;
        return common;
    }
    IORegistryEntry *metaCast(const char *name) {
        return std::strcmp(type, name) == 0 ? this : nullptr;
    }
    void release() { assert(references > 1); --references; }
};
struct IODTNVRAM : IORegistryEntry {};
struct IOService : IORegistryEntry {
    std::map<std::string, IORegistryEntry *> children;
    IORegistryEntry *childFromPath(const char *name, int plane) {
        assert(plane == gIODTPlane);
        auto found = children.find(name);
        if (found == children.end()) return nullptr;
        ++found->second->references;
        return found->second;
    }
};
#define OSDynamicCast(type, object) dynamic_cast<type *>(object)
#define VERSION_MAJOR 24
struct ArmDTPlatform {
    const char *excludeList();
    bool configure(IOService *);
};
#include "exclusions.inc"
#include "boot-check.inc"
#define kprintf(...) ((void)0)
#define IOLog(...) ((void)0)
#include "configure-inputs.inc"

struct Chosen : IORegistryEntry {
    bool proxy{true};
    void removeProperty(const char *name) {
        assert(!std::strcmp(name, "nvram-proxy-data"));
        proxy = false;
    }
};
struct Selection {
    bool selected{false};
    void setObject(const char *) { selected = true; }
};
// The board supplies empty or singleton ASCII name lists to IODTFindMatchingEntries.
bool IODTMatchNubWithKeys(const char *name, const char *keys) {
    std::string_view list(keys);
    if (list == "()") return false;
    assert(list.size() > 4 && list.substr(0, 2) == "('" && list.substr(list.size() - 2) == "')");
    return list.substr(2, list.size() - 4) == name;
}
bool enumerated(const char *next, const char *keys) {
    Selection selection;
    Selection *result = &selection;
    bool cmp, minus = true; // processTopLevel uses kIODTExclusive for publication
#include "dt-selection.inc"
    return selection.selected;
}

int main(int argc, char **argv) {
    assert(argc > 2);
    std::ifstream input(argv[1], std::ios::binary);
    assert(input.is_open());
    std::vector<uint8_t> bank(std::istreambuf_iterator<char>{input}, std::istreambuf_iterator<char>{});
    assert(bank.size() == 8192);
    IONVRAMCHRPHandler reader;
    reader._bankSize = bank.size();
    assert(reader.unserializeImage(bank.data(), bank.size()) == kIOReturnSuccess);
    assert(reader._version == kNVRAMVersion1 && reader._generation == 0);
    assert(reader._commonPartitionOffset == 48 && reader._commonPartitionSize == 2048);
    assert(reader._systemPartitionSize == 0 && reader._varDict);

    IODTNVRAM options;
    IORegistryEntry common, plain;
    Chosen chosen;
    IOService root;
    ArmDTPlatform platform;
    root.children = {{"cpus", &plain}, {"arm-io", &plain}, {"defaults", &plain}, {"chosen", &chosen}};
    common.type = "IODTNVRAMVariables";
    plain.common = &common;
    assert(!platform.configure(&root));
    root.children["options"] = &plain;
    assert(!platform.configure(&root));
    root.children["options"] = &options;
    assert(!platform.configure(&root));
    options.common = &plain;
    assert(!platform.configure(&root) && plain.references == 1);
    options.common = &common;
#ifdef RELEASE
    auto entry = &chosen;
    const char *proxyDataKey = "nvram-proxy-data";
#include "release-cleanup.inc"
    assert(!chosen.proxy);
#else
    assert(chosen.proxy);
#endif
    assert(platform.configure(&root));
    assert(options.references == 1 && common.references == 1 && plain.references == 1);
    int topEnd = 3 + std::stoi(argv[2]);
    assert(topEnd < argc);
    for (int i = 3; i < topEnd; ++i) {
        assert(enumerated(argv[i], platform.excludeList()) == (std::strcmp(argv[i], "options") != 0));
        assert(enumerated(argv[i], "()"));
    }
    for (int i = topEnd; i < argc; ++i) {
        assert(enumerated(argv[i], nullptr));
    }
}
