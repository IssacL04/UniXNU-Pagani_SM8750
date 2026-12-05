// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

// Wire identifiers omitted from the public 2238.120.5 headers. Values are from
// the 22H384 HID family: its inductive usage table, start routine, property
// notifications, and restricted property table.
#define kHIDPage_AppleVendor 0xff00
#define kHIDPage_AppleVendorUARP 0xff27
#define kHIDPage_AppleVendorBattery 0xff0d
#define kHIDUsage_AppleVendorUARP_Input 1
#define kHIDUsage_AppleVendor_MultipleInterfaces 0x1a

#define kIOHIDDevicePrivilegedKey "Privileged"
#define kIOHIDMultipleInterfaceEnabledKey "MultipleInterfaceEnabled"
#define kIOHIDDKStartKey "HIDDKStart"
#define kIOHIDDeviceForceInterfaceRematchKey "IOHIDDeviceForceInterfaceRematch"
#define kIOHIDDeviceMessagePropertyUpdateKeys "DeviceOpenedByEventSystem", "TimeSyncEnabled"
#define kIOHIDProtectedAccessKey "ProtectedAccess"
#define kIOHIDRMDeviceStateKey "HIDRMDeviceState"
#define kIOHIDRegisterServiceKey "RegisterService"
#define kIOHIDRequiresTCCAuthorizationKey "RequiresTCCAuthorization"
#define kIOHIDExtendedDataKey "ExtendedData"
#define kIOHIDDeviceGameControllerSupportKey "GameControllerSupportedHIDDevice"
#define kIOHIDTimeSyncEnabledKey "TimeSyncEnabled"
#define kIOHIDPropagatePropertyKeys "DeviceOpenedByEventSystem", "TimeSyncEnabled"
// The queue checks bits 16 and 17 of the cached open options on 22H384.
#define kIOHIDOptionsPrivateTypeNoDroppedReports (1u << 16)
#define kIOHIDOptionsPrivateTypeIgnoreTaskSuspend (1u << 17)

// IOHIDDevice uses this enum only for local comparisons after reading the registry string.
enum HIDRMDeviceState {
    kHIDRMDeviceStateUnknown, kHIDRMDeviceStateAllowed, kHIDRMDeviceStateDenied, kHIDRMDeviceStateApproving
};
