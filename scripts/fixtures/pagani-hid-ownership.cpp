// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the compiled mobile branches of IOHIDDevice and IOHIDFamilyPrivate.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <set>
#include <string>

using IOOptionBits = unsigned;
using SInt32 = int32_t;
constexpr unsigned kIOHIDOptionsTypeSeizeDevice = 1;
constexpr unsigned kIOMessageServiceIsRequestingClose = 1;
constexpr int NX_LASTEVENT = 28, NX_HARDWARE_TICKLE = NX_LASTEVENT + 1;
#define TARGET_OS_OSX 0
#define IOLog(...) ((void)0)
#define HIDLogInfo(...) ((void)0)
#define HIDLogError(...) ((void)0)
#define HIDDeviceLog(...) ((void)0)
#define IOHID_DEBUG_CODE(code) static_cast<unsigned>(code)
#define __Require_Action(expr, label, action) do { if (!(expr)) { action; goto label; } } while (0)

struct IOPMrootDomain;
struct IOService {
    static IOPMrootDomain *root;
    static IOPMrootDomain *getPMRootDomain() { return root; }
};
IOPMrootDomain *IOService::root = nullptr;

struct IOPMrootDomain {
    unsigned requests = 0;
    IOService *lastSender = nullptr;
    std::string reason;
    void requestUserActive(IOService *sender, const char *value) {
        ++requests;
        lastSender = sender;
        reason = value;
    }
};

struct OSSet {
    std::set<const IOService *> clients;
    bool containsObject(const IOService *s) const { return clients.count(s); }
    bool setObject(IOService *s) { return clients.insert(s).second; }
    void removeObject(IOService *s) { clients.erase(s); }
    size_t getCount() const { return clients.size(); }
};

// Wake policy is evaluated by the real methods. This fixture observes their
// ownership argument, leaving hardware wake policy to the kernel.
bool ShouldPostDisplayActivityTickles(IOService *, OSSet *, bool seized) { return !seized; }
bool ShouldPostDisplayActivityTicklesForWakeDevice(IOService *, OSSet *, bool seized) { return seized; }

struct IOHIDDevice : IOService {
    OSSet storage;
    OSSet *_clientSet = &storage;
    IOService *_seizedClient = nullptr;
    bool _performTickle = false, _performWakeTickle = false;
    unsigned closeRequests = 0;
    void messageClients(unsigned message, void *options) {
        assert(message == kIOMessageServiceIsRequestingClose);
        assert(reinterpret_cast<uintptr_t>(options) & kIOHIDOptionsTypeSeizeDevice);
        ++closeRequests;
    }
    bool handleOpen(IOService *, IOOptionBits, void *);
    void handleClose(IOService *, IOOptionBits);
    bool handleIsOpen(const IOService *) const;
};

#include "hid-ownership-methods.inc"

int main() {
    IOHIDDevice device;
    IOService reader, owner, contender;
    assert(!device.handleIsOpen(nullptr));
    assert(device.handleOpen(&reader, 0, nullptr));
    assert(device.handleOpen(&reader, 0, nullptr) && device.storage.getCount() == 1);
    assert(device.handleOpen(&owner, kIOHIDOptionsTypeSeizeDevice, nullptr));
    assert(device.closeRequests == 1 && device._seizedClient == &owner);
    assert(!device.handleOpen(&contender, kIOHIDOptionsTypeSeizeDevice, nullptr));
    assert(device.handleIsOpen(&contender) && device.closeRequests == 1);
    device.handleClose(&contender, 0);
    assert(device._seizedClient == &owner && device._performWakeTickle && !device._performTickle);
    device.handleClose(&owner, 0);
    assert(!device._seizedClient && device._performTickle && !device._performWakeTickle);
    device.handleClose(&reader, 0);
    assert(!device.handleIsOpen(nullptr));

    IOPMrootDomain pm;
    IOHIDSystemActivityTickle(0, &device);
    IOService::root = &pm;
    IOHIDSystemActivityTickle(0, nullptr);
    IOHIDSystemActivityTickle(-1, &device);
    IOHIDSystemActivityTickle(NX_HARDWARE_TICKLE + 1, &device);
    assert(pm.requests == 0);
    IOHIDSystemActivityTickle(0, &device);
    IOHIDSystemActivityTickle(NX_LASTEVENT, &reader);
    assert(pm.requests == 2 && pm.lastSender == &reader);
    IOHIDSystemActivityTickle(NX_HARDWARE_TICKLE, &device);
    assert(pm.requests == 3 && pm.lastSender == &device);
    assert(pm.reason == "kIOHIDSystemActivityTickle NX_HARDWARE_TICKLE");
}
