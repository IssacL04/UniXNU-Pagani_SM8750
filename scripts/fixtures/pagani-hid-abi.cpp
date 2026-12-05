// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compile the physical driver's shared report methods against the public Darwin 24 class.
#include <IOKit/hid/IOHIDDevice.h>
#include <IOKit/hid/IOHIDInterface.h>
#include <IOKit/hid/IOHIDLibUserClient.h>
#include <IOKit/hid/IOHIDUsageTables.h>
#include <IOKit/hid/IOHIDInductiveAllowList.h>
#include "ReportTransport.h"

__attribute__((used, section("__TEXT,__hid_usages")))
static const uint16_t paganiHidInductiveUsages[][3] = { InductiveAllowList };
static_assert(sizeof(paganiHidInductiveUsages) == 8 * 3 * sizeof(uint16_t));

static_assert(sizeof(IOHIDInterface) == 264 && sizeof(IOHIDLibUserClient) == 416);
static_assert(sizeof(IOHIDOOBReportDescriptor) == 256);
static_assert(kIOHIDLibUserClientNumCommands == 19);
static_assert(kIOHIDReportTypeInput == 0, "shared input report type");
static_assert(sizeof(IOHIDDevice) == PAGANI_DONOR_HID_BYTES, "22H384 IOHIDDevice instance layout");
static_assert(sizeof(OSAction_IOHIDDevice__CompleteReport) == 32, "22H384 HID completion action layout");

class PaganiHidAbiProbe : public IOHIDDevice {
public:
    bool touch;
    IOReturn newReportDescriptor(IOMemoryDescriptor **out) const override;
    IOReturn submit(const void *bytes, size_t length);
};

IOReturn PaganiHidAbiProbe::newReportDescriptor(IOMemoryDescriptor **out) const {
    return paganiNewReportDescriptor(touch, out);
}

IOReturn PaganiHidAbiProbe::submit(const void *bytes, size_t length) {
    return paganiSubmitInput(*this, bytes, length);
}
