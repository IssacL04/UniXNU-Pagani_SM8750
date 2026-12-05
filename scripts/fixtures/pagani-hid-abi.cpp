// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compile the physical driver's shared report methods against the public Darwin 24 class.
#include <IOKit/hid/IOHIDDevice.h>
#include "ReportTransport.h"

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
