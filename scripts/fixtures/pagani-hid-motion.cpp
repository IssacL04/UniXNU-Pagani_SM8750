// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host IOKit storage for the production device and Apple's report handlers.
#include "IOHIDDescriptorParser.h"
#include "IOHIDUsageTables.h"
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iterator>
#include <vector>

using AbsoluteTime = uint64_t;
using IOOptionBits = uint32_t;
using IOReturn = int;
enum IOHIDReportType { kIOHIDReportTypeInput, kIOHIDReportTypeOutput, kIOHIDReportTypeFeature };
enum { kIOReturnSuccess, kIOReturnBadArgument, kIOReturnNoMemory, kIOReturnError, kIOReturnOffline, kIOReturnUnsupported };
enum { kIODirectionNone };
#define OSDeclareDefaultStructors(T)
#define OSDefineMetaClassAndStructors(T, B)
#define OSDynamicCast(T, x) static_cast<T *>(x)
struct IOHIDDevice;
struct IOWorkLoop {
    static IOWorkLoop *workLoop() { return new IOWorkLoop; }
    void release() { delete this; }
};
struct IOService {
    virtual bool start(IOService *) { return true; }
    virtual void stop(IOService *) {}
    virtual void free() {}
    virtual IOWorkLoop *getWorkLoop() const { return nullptr; }
    unsigned refs = 1;
    void retain() { ++refs; }
    void release() { assert(refs > 1); --refs; }

    std::vector<IOHIDDevice *> children;
    unsigned attachFailures = 0, startFailures = 0;
    unsigned attaches = 0, detaches = 0, terminations = 0;
};
enum {kIOServiceRequired = 1};
struct OSString { static OSString *withCString(const char *) { return nullptr; } };
struct IOMemoryDescriptor {
    std::vector<uint8_t> bytes;
    size_t getLength() const { return bytes.size(); }
    void setLength(size_t n) { bytes.resize(n); }
    size_t readBytes(size_t off, void *dst, size_t n) {
        n = std::min(n, bytes.size() - off);
        std::memcpy(dst, bytes.data() + off, n);
        return n;
    }
    size_t writeBytes(size_t off, const void *src, size_t n) {
        n = std::min(n, bytes.size() - off);
        std::memcpy(bytes.data() + off, src, n);
        return n;
    }
    void release() { delete this; }
    static IOMemoryDescriptor *withBytes(const uint8_t *p, size_t n, int) { return new IOMemoryDescriptor{{p, p + n}}; }
};
using IOBufferMemoryDescriptor = IOMemoryDescriptor;
struct IOHIDDevice {
    IOService *provider = nullptr;
    bool inactive = false;
    AbsoluteTime stamp = 0;
    unsigned reports = 0;
    std::vector<uint8_t> last;
    virtual ~IOHIDDevice() = default;
    virtual OSString *newProductString() const = 0;
    virtual OSString *newTransportString() const = 0;
    virtual IOReturn newReportDescriptor(IOMemoryDescriptor **) const = 0;
    virtual IOReturn getReport(IOMemoryDescriptor *, IOHIDReportType, IOOptionBits) = 0;
    virtual IOReturn setReport(IOMemoryDescriptor *, IOHIDReportType, IOOptionBits) = 0;
    unsigned refs = 1;
    bool attach(IOService *parent) {
        if (parent->attachFailures) { --parent->attachFailures; return false; }
        provider = parent;
        ++parent->attaches;
        parent->children.push_back(this);
        return true;
    }
    bool start(IOService *parent) {
        assert(handleStart(parent));
        if (parent->startFailures) { --parent->startFailures; handleStop(parent); return false; }
        return true;
    }
    void detach(IOService *parent) {
        assert(provider == parent);
        provider = nullptr;
        ++parent->detaches;
        auto &children = parent->children;
        children.erase(std::find(children.begin(), children.end(), this));
    }
    bool terminate(unsigned flags) {
        assert(flags == kIOServiceRequired && !inactive);
        inactive = true;
        ++provider->terminations;
        ++refs; // model an outstanding client delaying stop/detach
        return true;
    }
    void finishTermination() {
        assert(inactive);
        handleStop(provider);
        detach(provider);
        release();
    }
    bool init() { return true; }
    virtual bool handleStart(IOService *) { return true; }
    virtual void handleStop(IOService *) {}
    bool setProperty(const char *, bool) { return true; }
    IOService *getProvider() { return provider; }
    bool isInactive() { return inactive; }
    void release() { if (!--refs) delete this; }
    IOReturn handleReportWithTime(AbsoluteTime t, IOMemoryDescriptor *data, IOHIDReportType type, IOOptionBits options) {
        assert(type == kIOHIDReportTypeInput && !options);
        ++reports;
        stamp = t;
        last = data->bytes;
        return kIOReturnSuccess;
    }
};
#include "PaganiMotionDevice.cpp"
#include "PaganiMotionSession.cpp"

using SInt64 = int64_t;
using IOFixed = int32_t;
enum IOHIDValueScaleType { kIOHIDValueScaleTypeCalibrated, kIOHIDValueScaleTypeExponent };
// Only Sensor-page usages occur in these descriptors.
enum { kHIDPage_AppleVendorMotion = 0xfffe, kHIDUsage_AppleVendorMotion_Type,
       kHIDUsage_AppleVendorMotion_Path, kHIDUsage_AppleVendorMotion_Generation };
struct IOHIDElementPrivate {
    HIDValueCapabilities caps{};
    unsigned usage = 0;
    int32_t value = 0;
    int32_t _unitExponent = 0;
    struct Calibration { int min, max, satMin, satMax, dzMin, dzMax; } *_calibration = nullptr;
    UInt32 getUsagePage() const { return caps.usagePage; }
    UInt32 getUsage() const { return usage; }
    UInt32 getValue() const { return value; }
    SInt32 getLogicalMin() const { return caps.logicalMin; }
    SInt32 getLogicalMax() const { return caps.logicalMax; }
    SInt32 getPhysicalMin() const { return caps.physicalMin; }
    SInt32 getPhysicalMax() const { return caps.physicalMax; }
    UInt32 getReportID() const { return caps.reportID; }
    AbsoluteTime getTimeStamp() const { return 0; }
    IOFixed getScaledFixedValue(IOHIDValueScaleType);
};
using IOHIDElement = IOHIDElementPrivate;
struct Axes {
    std::array<IOHIDElement, 3> axis;
    size_t getCount() const { return axis.size(); }
    IOHIDElement *getObject(unsigned i) { return &axis.at(i); }
};
struct IOHIDEvent {
    unsigned kind;
    AbsoluteTime stamp;
    std::array<int32_t, 3> values;
    void release() { delete this; }
#define FACTORY(name, sensor) \
    static IOHIDEvent *name(AbsoluteTime t, int x, int y, int z, UInt32 type, UInt32 sub, UInt32 gen, UInt32 opt) { \
        assert(!type && !sub && !gen && !opt); return new IOHIDEvent{sensor, t, {x, y, z}}; }
    FACTORY(accelerometerEvent, PaganiSensorAccel)
    FACTORY(gyroEvent, PaganiSensorGyro)
    FACTORY(compassEvent, PaganiSensorMag)
#undef FACTORY
};
struct IOHIDEventDriver {
    struct Group { Axes *elements = nullptr; } _accel, _gyro, _compass;
    std::vector<IOHIDEvent> events;
    void dispatchEvent(IOHIDEvent *e) { events.push_back(*e); }
    void handleAccelReport(AbsoluteTime, UInt32);
    void handleGyroReport(AbsoluteTime, UInt32);
    void handleCompassReport(AbsoluteTime, UInt32);
    void deliver(AbsoluteTime stamp, UInt32 id) {
        handleAccelReport(stamp, id);
        handleGyroReport(stamp, id);
        handleCompassReport(stamp, id);
    }
};
#define __Require_Quiet(x, label) do { if (!(x)) goto label; } while (0)
#include "motion-methods.inc"

static IOService provider;
static unsigned wakes, lastKind;
static void demand(IOService *source, unsigned kind) {
    assert(source == &provider);
    ++wakes;
    lastKind = kind;
}

// Service 400 report indication, SUID 0x5678:0x1234, event 1025 at one
// QTimer second, three float values (9.80665, 1, -0.5) and accuracy 3.
static const uint8_t samplePacket[] = {
    0x04, 0x00, 0x00, 0x21, 0x00, 0x3c, 0x00, 0x02, 0x39, 0x00, 0x37, 0x00,
    0x0a, 0x12, 0x09, 0x34, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x11,
    0x78, 0x56, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x12, 0x21, 0x0d, 0x01,
    0x04, 0x00, 0x00, 0x11, 0x00, 0xf8, 0x24, 0x01, 0x00, 0x00, 0x00, 0x00,
    0x1a, 0x11, 0x0d, 0x0a, 0xe8, 0x1c, 0x41, 0x0d, 0x00, 0x00, 0x80, 0x3f,
    0x0d, 0x00, 0x00, 0x00, 0xbf, 0x10, 0x03,
};

static void replayIndication(unsigned kind, PaganiMotionDevice *device) {
    const auto &packet = samplePacket;
    SnsOps ops{};
    ops.context = device;
    ops.now_ms = [](void *) -> uint64_t { return 1010; };
    ops.send = [](void *, unsigned, uint32_t, uint32_t, const uint8_t *, uint32_t) { return 0; };
    ops.sample = [](void *ctx, const SnsSample *sample) {
        assert(sample->timestamp == 19200000 && sample->status == 3);
        // Model the provider's conversion to a 24 MHz Mach clock.
        assert(static_cast<PaganiMotionDevice *>(ctx)->submit(*sample, sample->timestamp * 5 / 4) == kIOReturnSuccess);
    };
    SnsConfig config{};
    config.mode = 3;
    SnsCore core;
    sns_core_init(&core, &ops, &config);
    sns_core_server(&core, 1, 5, 0x1a, 0, 1);
    core.sensor[kind].found = 1;
    core.sensor[kind].suid = {0x1234, 0x5678};
    unsigned before = device->reports;
    sns_core_receive(&core, 1 + kind, 5, 0x1b, packet, sizeof packet);
    sns_core_receive(&core, 1 + kind, 5, 0x1a, packet, sizeof packet - 1);
    assert(core.stale == 1 && core.malformed == 1 && device->reports == before);
    sns_core_receive(&core, 1 + kind, 5, 0x1a, packet, sizeof packet);
    assert(core.sensor[kind].events == 1 && device->reports == before + 1);
}

static void checkSensor(unsigned kind, unsigned usage, unsigned firstAxis) {
    auto *device = PaganiMotionDevice::withSensor(kind, demand);
    assert(device);
    IOMemoryDescriptor *descriptor = nullptr;
    assert(device->newReportDescriptor(&descriptor) == kIOReturnSuccess);
    HIDPreparsedDataRef parsed = nullptr;
    assert(!HIDOpenReportDescriptor(descriptor->bytes.data(), descriptor->getLength(), &parsed, kHIDFlag_StrictErrorChecking));
    HIDCapabilities caps{};
    assert(!HIDGetCapabilities(parsed, &caps));
    assert(caps.usagePage == kHIDPage_Sensor && caps.usage == usage && caps.inputReportByteLength == 13 && caps.featureReportByteLength == 5);
    IOMemoryDescriptor feature{{1, 0x20, 0x4e, 0, 0}};
    assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnOffline);
    device->provider = &provider;
    assert(static_cast<IOHIDDevice *>(device)->handleStart(&provider));
    wakes = 0;
    for (unsigned interval : {20000u, 0x12345678u, 0u}) {
        feature.bytes[0] = 1;
        assert(!HIDSetUsageValue(kHIDFeatureReport, 32, 0, 0x30e, interval, parsed, feature.bytes.data(), 5));
        assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess);
        assert(lastKind == kind && device->intervalMicroseconds() == interval);
        feature.bytes.assign(13, 0xee); // IOHIDDevice may allocate the maximum report size.
        assert(device->getReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess);
        assert(feature.getLength() == 5);
        SInt32 readback = -1;
        assert(!HIDGetUsageValue(kHIDFeatureReport, 32, 0, 0x30e, &readback, parsed, feature.bytes.data(), 5));
        assert(readback == static_cast<int32_t>(interval));
    }
    feature.bytes[4] = 0x80;
    assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnBadArgument);
    feature.bytes[0] = 2;
    feature.bytes[4] = 0;
    assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnBadArgument);
    assert(device->setReport(&feature, kIOHIDReportTypeInput, 1) == kIOReturnUnsupported);
    feature.bytes.pop_back();
    assert(device->getReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnBadArgument);
    assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnBadArgument);
    assert(wakes == 3 && !device->intervalMicroseconds());

    Axes axes;
    IOHIDEventDriver driver;
    IOHIDEventDriver::Group *groups[] = {&driver._accel, &driver._gyro, &driver._compass};
    groups[kind]->elements = &axes;
    for (unsigned i = 0; i < 3; ++i) {
        auto &a = axes.axis[i];
        a.usage = firstAxis + i;
        UInt32 n = 1;
        assert(!HIDGetSpecificValueCapabilities(kHIDInputReport, 32, 0, a.usage, &a.caps, &n, parsed) && n == 1);
        a._unitExponent = a.caps.unitExponent;
    }
    auto decode = [&] {
        for (auto &a : axes.axis)
            assert(!HIDGetUsageValue(kHIDInputReport, 32, 0, a.usage, &a.value, parsed, device->last.data(), 13));
    };
    SnsSample sample{};
    sample.kind = (kind + 1) % 3;
    assert(device->submit(sample, 19) == kIOReturnBadArgument);
    sample.kind = kind;
    assert(device->submit(sample, 0) == kIOReturnBadArgument && !device->reports);
    // The units produced by the manager: face-up gravity, rad/s and microtesla.
    const int32_t one = kind == PaganiSensorAccel ? sfx_accel_ios(0x411ce80a) : sfx_fixed(0x3f800000);
    assert(one == (kind == PaganiSensorAccel ? -65536 : 65536));
    const int32_t inputs[] = {one, 0, -1, 1, -131073, 0x2abc1234, -(1 << 30), 1 << 30, INT32_MIN, INT32_MAX};
    constexpr unsigned count = sizeof inputs / sizeof inputs[0];
    for (unsigned n = 0; n < count; ++n) {
        for (unsigned i = 0; i < 3; ++i) sample.value[i] = inputs[(n + 3 * i) % count];
        AbsoluteTime t = 0x100000000ull + n;
        assert(device->submit(sample, t) == kIOReturnSuccess && device->last.size() == 13 && device->last[0] == 2);
        decode();
        driver.deliver(device->stamp, 1);
        assert(driver.events.size() == n);
        driver.deliver(device->stamp, device->last[0]);
        assert(driver.events.size() == n + 1);
        const auto &event = driver.events.back();
        assert(event.kind == kind && event.stamp == t);
        for (unsigned i = 0; i < 3; ++i)
            assert(event.values[i] == std::clamp(sample.value[i], -(1 << 30), 1 << 30));
    }
    replayIndication(kind, device);
    decode();
    driver.deliver(device->stamp, device->last[0]);
    const auto &fromHub = driver.events.back();
    const std::array<int32_t, 3> expected = kind == PaganiSensorAccel ? std::array{-65536, -6683, 3341}
                                                                      : std::array{642689, 65536, -32768};
    assert(driver.events.size() == count + 1 && fromHub.stamp == 24000000 && fromHub.kind == kind && fromHub.values == expected);
    feature.bytes = {1, 2, 0, 0, 0};
    assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess);
    static_cast<IOHIDDevice *>(device)->handleStop(&provider);
    assert(device->intervalMicroseconds() == 0 && wakes == 5);
    assert(device->setReport(&feature, kIOHIDReportTypeFeature, 1) == kIOReturnOffline);
    assert(device->submit(sample, 19) == kIOReturnOffline);
    assert(!HIDCloseReportDescriptor(parsed));
    descriptor->release();
    device->release();
}

#include "pagani-hid-ssc.inc"
#include "pagani-hid-hub.inc"

int main() {
    checkSession();
    checkHub();
    assert(!PaganiMotionDevice::withSensor(PaganiSensorLight, demand));
    assert(!PaganiMotionDevice::withSensor(PaganiSensorAccel, nullptr));
    checkSensor(PaganiSensorAccel, kHIDUsage_Snsr_Motion_Accelerometer3D, kHIDUsage_Snsr_Data_Motion_AccelerationAxisX);
    checkSensor(PaganiSensorGyro, kHIDUsage_Snsr_Motion_Gyrometer3D, kHIDUsage_Snsr_Data_Motion_AngularVelocityXAxis);
    checkSensor(PaganiSensorMag, kHIDUsage_Snsr_Orientation_Compass3D, kHIDUsage_Snsr_Data_Orientation_MagneticFluxXAxis);
    puts("PASS motion: 3 SSC indications and 30 boundary reports through the Apple parser, scaler and event handlers; intervals and teardown");
}
