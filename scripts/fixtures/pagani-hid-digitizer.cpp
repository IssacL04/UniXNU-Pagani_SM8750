// SPDX-License-Identifier: BSD-2-Clause-Patent
// Run Apple's digitizer collection and transducer methods with parser-decoded
// elements. Only the kernel object storage, clock and dispatch sink are modeled.
#include "IOHIDDescriptorParser.h"
#include "IOHIDUsageTables.h"
#include "S3910.h"
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <vector>

using AbsoluteTime = uint64_t;
using IOFixed = int32_t;
using IOHIDDigitizerTransducerType = unsigned;
enum { kDigitizerTransducerTypeFinger = 2, kDigitizerTransducerTypeHand = 3,
       kIOHIDDigitizerTransducerTypeFinger = 2, kIOHIDDigitizerTransducerTypeHand = 3 };
enum { kIOHIDDigitizerEventRange = 1, kIOHIDDigitizerEventTouch = 2,
       kIOHIDDigitizerEventPosition = 4, kIOHIDDigitizerEventCancel = 128 };
// These keys index host storage only. The reports contain USB HID usage IDs.
enum { kIOHIDEventFieldDigitizerX, kIOHIDEventFieldDigitizerY, kIOHIDEventFieldDigitizerRange,
       kIOHIDEventFieldDigitizerType, kIOHIDEventFieldDigitizerEventMask, kIOHIDEventFieldDigitizerTouch,
       kIOHIDEventFieldDigitizerCollection, kIOHIDEventFieldDigitizerButtonMask, kIOHIDEventFieldDigitizerQuality,
       kIOHIDEventFieldDigitizerIrregularity, kIOHIDEventFieldDigitizerMajorRadius,
       kIOHIDEventFieldDigitizerMinorRadius, kIOHIDEventFieldDigitizerQualityRadiiAccuracy, fieldCount };
enum { kIOHIDValueScaleTypePhysical, kIOHIDValueScaleTypeCalibrated };
enum { kIOHIDDigitizerOrientationTypeTilt, kIOHIDDigitizerOrientationTypeQuality };
enum { kHIDPage_AppleVendorMultitouch = 0xff00, kHIDUsage_AppleVendorMultitouch_SignalSum = 1,
       kHIDUsage_AppleVendorMultitouch_UnfilteredX, kHIDUsage_AppleVendorMultitouch_UnfilteredY };
#define TRUE true
#define OSDynamicCast(type, obj) dynamic_cast<type *>(obj)
#define OSSafeReleaseNULL(obj) do { if (obj) (obj)->release(); (obj) = nullptr; } while (0)
#define __Require(test, label) do { if (!(test)) goto label; } while (0)
#define __Require_Quiet __Require
#define __Require_Action(test, label, action) do { if (!(test)) { action; goto label; } } while (0)
#define __Require_Action_Quiet __Require_Action
#define HIDServiceLog(...) ((void)0)
#define HIDServiceLogError(...) std::abort()
#define CMP_ABSOLUTETIME(a, b) (*(a) != *(b))
static IOFixed CAST_INTEGER_TO_FIXED(int x) { return x * 65536; }
static IOFixed IOFixedDivide(IOFixed a, IOFixed b) { return int64_t(a) * 65536 / b; }
static void setButtonState(UInt32 *state, unsigned bit, unsigned value) {
    *state = (*state & ~(1u << bit)) | (!!value << bit);
}

struct OSObject {
    unsigned refs = 1;
    virtual ~OSObject() = default;
    void release() { if (--refs == 0) delete this; }
};
struct OSArray : OSObject {
    std::vector<OSObject *> members;
    static OSArray *withCapacity(unsigned) { return new OSArray; }
    void setObject(OSObject *obj) { ++obj->refs; members.push_back(obj); }
    unsigned getCount() const { return members.size(); }
    OSObject *getObject(unsigned i) const { return members.at(i); }
    unsigned getNextIndexOfObject(OSObject *obj, unsigned from) const {
        return std::find(members.begin() + from, members.end(), obj) - members.begin();
    }
    ~OSArray() { for (auto *obj : members) obj->release(); }
};
struct OSData { unsigned getLength() { std::abort(); } void *getBytesNoCopy() { std::abort(); } };
struct IOHIDElement : OSObject {
    unsigned page, usage, value = 0;
    AbsoluteTime stamp = 0;
    IOHIDElement(unsigned p, unsigned u) : page(p), usage(u) {}
    unsigned getUsagePage() const { return page; }
    unsigned getUsage() const { return usage; }
    unsigned getValue() const { return value; }
    unsigned getReportID() const { return 3; }
    AbsoluteTime getTimeStamp() const { return stamp; }
    int getPhysicalMax() const { return 0; }
    int getLogicalMax() const { return 32767; }
    IOFixed getScaledFixedValue(unsigned) const { return int64_t(value) * 65536 / getLogicalMax(); }
    OSData *getDataValue(unsigned = 0) { std::abort(); }
};
struct DigitizerTransducer : OSObject {
    unsigned type = kDigitizerTransducerTypeFinger;
    OSArray *elements = new OSArray;
    ~DigitizerTransducer() { elements->release(); }
};
struct TransducerState : OSObject {
    bool indexedByElement = false, touch = false, inRange = false;
    UInt32 index = 0;
    IOFixed X = 0, Y = 0, Z = 0;
    static TransducerState *newState(bool indexed, UInt32 id) {
        auto *state = new TransducerState;
        state->index = id;
        state->indexedByElement = indexed;
        return state;
    }
};
struct IOHIDEvent : OSObject {
    unsigned id;
    std::array<int, fieldCount> values{};
    OSArray children;
    explicit IOHIDEvent(unsigned index) : id(index) {}
    int getIntegerValue(unsigned k) const { return values.at(k); }
    IOFixed getFixedValue(unsigned k) const { return values.at(k); }
    void setIntegerValue(unsigned k, int v) { values.at(k) = v; }
    void setFixedValue(unsigned k, IOFixed v) { values.at(k) = v; }
    void appendChild(IOHIDEvent *e) { children.setObject(e); }
    static IOHIDEvent *digitizerEvent(AbsoluteTime, unsigned id, unsigned type, bool range,
                                      unsigned buttons, IOFixed x, IOFixed y, IOFixed, IOFixed, IOFixed, IOFixed, unsigned) {
        auto *e = new IOHIDEvent(id);
        e->setIntegerValue(kIOHIDEventFieldDigitizerType, type);
        e->setIntegerValue(kIOHIDEventFieldDigitizerRange, range);
        e->setIntegerValue(kIOHIDEventFieldDigitizerButtonMask, buttons);
        e->setFixedValue(kIOHIDEventFieldDigitizerX, x);
        e->setFixedValue(kIOHIDEventFieldDigitizerY, y);
        return e;
    }
    static IOHIDEvent *vendorDefinedEvent(AbsoluteTime, unsigned, unsigned, unsigned, UInt8 *, unsigned) { std::abort(); }
};
struct IOHIDEventDriver {
    struct {
        OSArray *transducers = new OSArray, *transducerStates = nullptr, *buttons = nullptr;
        IOHIDElement *noiseMetric = nullptr, *touchCancelElement = nullptr, *relativeScanTime = nullptr;
        IOFixed centroidX = 0, centroidY = 0;
    } _digitizer;
    bool _appleVendorSupported = false;
    IOHIDEvent *output = nullptr;
    UInt32 getButtonStateFromElements(OSArray *);
    IOHIDEvent *createDigitizerTransducerEventForReport(DigitizerTransducer *, AbsoluteTime, UInt32);
    void handleDigitizerCollectionReport(AbsoluteTime, UInt32);
    void dispatchEvent(IOHIDEvent *event) { assert(!output); ++event->refs; output = event; }
    ~IOHIDEventDriver() {
        OSSafeReleaseNULL(output);
        OSSafeReleaseNULL(_digitizer.transducerStates);
        _digitizer.transducers->release();
    }
};
#include "digitizer-methods.inc"

extern "C" void check_collection_event(HIDPreparsedDataRef data, uint8_t *report, unsigned mask, unsigned previous) {
    static IOHIDEventDriver driver;
    static AbsoluteTime now = 0;
    ++now;
    for (unsigned slot = 0; slot < S3910_CONTACTS; ++slot) {
        unsigned collection = slot + 2;
        if (now == 1) {
            auto *finger = new DigitizerTransducer;
            for (unsigned usage : {0x42u, 0x47u, 0x37u, 0x51u, 0x30u, 0x31u}) {
                unsigned page = usage == 0x30 || usage == 0x31 ? 1 : 13;
                if (page == 13 && usage != 0x51) {
                    HIDButtonCaps caps;
                    UInt32 n = 1;
                    if (HIDGetSpecificButtonCaps(kHIDInputReport, page, collection, usage, &caps, &n, data) || !n)
                        continue;
                }
                auto *e = new IOHIDElement(page, usage);
                finger->elements->setObject(e);
                e->release();
            }
            driver._digitizer.transducers->setObject(finger);
            finger->release();
        }
        auto *finger = static_cast<DigitizerTransducer *>(driver._digitizer.transducers->getObject(slot));
        HIDUsage flags[3];
        UInt32 count = 3;
        OSStatus rc = HIDGetButtonsOnPage(kHIDInputReport, 13, collection, flags, &count, data, report, 62);
        assert(rc == 0 || (rc == kHIDUsageNotFoundErr && count == 0));
        for (auto *obj : finger->elements->members) {
            auto *e = static_cast<IOHIDElement *>(obj);
            const unsigned old = e->value;
            if (e->page == 13 && e->usage != 0x51) {
                e->value = std::find(flags, flags + count, e->usage) != flags + count;
            } else {
                SInt32 value;
                assert(HIDGetUsageValue(kHIDInputReport, e->page, collection, e->usage, &value, data, report, 62) == 0);
                e->value = value;
            }
            // IOHIDElementPrivate timestamps the first sample and changes to absolute values.
            if (!e->stamp || e->value != old) e->stamp = now;
        }
    }
    driver.handleDigitizerCollectionReport(now, report[0]);
    assert(bool(driver.output) == bool(mask | previous));
    if (!driver.output) return;
    unsigned seen = 0, touching = 0, changed = 0;
    auto *event = driver.output;
    assert(event->getIntegerValue(kIOHIDEventFieldDigitizerCollection));
    assert(bool(event->getIntegerValue(kIOHIDEventFieldDigitizerTouch)) == bool(mask));
    for (auto *obj : event->children.members) {
        auto *child = static_cast<IOHIDEvent *>(obj);
        assert(child->id < S3910_CONTACTS);
        unsigned bit = 1u << child->id;
        assert(!(seen & bit));
        seen |= bit;
        assert(child->getIntegerValue(kIOHIDEventFieldDigitizerType) == kDigitizerTransducerTypeFinger);
        assert(child->getFixedValue(kIOHIDEventFieldDigitizerX) == int64_t(100 + child->id) * 65536 / 32767);
        assert(child->getFixedValue(kIOHIDEventFieldDigitizerY) == int64_t(200 - child->id) * 65536 / 32767);
        if (child->getIntegerValue(kIOHIDEventFieldDigitizerTouch)) touching |= bit;
        if (child->getIntegerValue(kIOHIDEventFieldDigitizerEventMask) & kIOHIDDigitizerEventTouch) changed |= bit;
    }
    assert(seen == (mask | previous) && touching == mask && changed == (mask ^ previous));
    OSSafeReleaseNULL(driver.output);
}
