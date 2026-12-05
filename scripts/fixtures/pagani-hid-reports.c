// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "IOHIDDescriptorParser.h"
#include "Buttons.h"
#include "Reports.h"
#include "S3910.h"
#include <assert.h>

static HIDPreparsedDataRef open_descriptor(const uint8_t *bytes, size_t size, unsigned page, unsigned usage) {
    HIDPreparsedDataRef data = NULL;
    assert(HIDOpenReportDescriptor((void *)bytes, size, &data, kHIDFlag_StrictErrorChecking) == 0);
    HIDCapabilities caps;
    assert(HIDGetCapabilities(data, &caps) == 0);
    assert(caps.usagePage == page && caps.usage == usage);
    return data;
}

static void check_length(HIDPreparsedDataRef data, uint8_t report_id, IOByteCount expected) {
    IOByteCount length = 0;
    assert(HIDGetReportLength(kHIDInputReport, report_id, &length, data) == 0 && length == expected);
}

static int value(HIDPreparsedDataRef data, uint8_t report[62], unsigned collection, unsigned page, unsigned usage) {
    SInt32 result;
    assert(HIDGetUsageValue(kHIDInputReport, page, collection, usage, &result, data, report, 62) == 0);
    return result;
}

static void check_touch(void) {
    HIDPreparsedDataRef data = open_descriptor(touchDescriptor, sizeof touchDescriptor, 0x0d, 4);
    uint8_t report[62];
    check_length(data, 3, sizeof report);
    // One controller frame with all ten slots occupied, in reverse contact-ID order.
    uint8_t payload[1 + 6 * S3910_CONTACTS] = { S3910_CONTACTS };
    for (unsigned n = 0; n < S3910_CONTACTS; ++n) {
        uint8_t *contact = &payload[1 + 6 * n];
        contact[0] = S3910_CONTACTS - 1 - n;
        contact[1] = 1;
        contact[2] = 10 + contact[0];
        contact[4] = 100 - contact[0];
    }
    struct s3910_frame down, empty = {0};
    assert(s3910_decode(payload, sizeof payload, 100, 100, &down) == 0);
    HIDCollectionNode nodes[2 + S3910_CONTACTS];
    UInt32 count = sizeof nodes / sizeof nodes[0];
    assert(HIDGetCollectionNodes(nodes, &count, data) == 0 && count == 2 + S3910_CONTACTS);
    for (unsigned phase = 0; phase < 3; ++phase) {
        s3910_hid_report(phase == 0 ? &down : &empty, phase == 1 ? &down : &empty, report);
        assert(report[0] == 3 && value(data, report, 0, 0x0d, 0x54) == (phase == 2 ? 0 : S3910_CONTACTS));
        if (phase == 2) break;
        for (unsigned id = 0; id < S3910_CONTACTS; ++id) {
            unsigned collection = 2 + id;
            assert(nodes[collection].collectionUsagePage == 0x0d && nodes[collection].collectionUsage == 0x22);
            assert(value(data, report, collection, 0x0d, 0x51) == (int)id);
            assert(value(data, report, collection, 1, 0x30) == (int)((10 + id) * 32767 / 100));
            assert(value(data, report, collection, 1, 0x31) == (int)((100 - id) * 32767 / 100));
            HIDUsage flags[3];
            UInt32 flag_count = 3;
            assert(HIDGetButtonsOnPage(kHIDInputReport, 0x0d, collection, flags, &flag_count,
                                       data, report, sizeof report) == 0);
            assert(flag_count == (phase == 0 ? 3u : 2u));
            assert(flags[flag_count - 1] == 0x37 && flags[flag_count - 2] == 0x47);
            assert(phase == 1 || flags[0] == 0x42);
        }
    }
    assert(HIDCloseReportDescriptor(data) == 0);
}

// IOHIDEventDriver visits every Finger collection, including padding beyond
// Contact Count. Only collections with Data Valid may update a contact ID.
void check_collection_event(HIDPreparsedDataRef data, uint8_t *report, unsigned mask, unsigned previous);

static void check_sparse_reports(void) {
    HIDPreparsedDataRef data = open_descriptor(touchDescriptor, sizeof touchDescriptor, 0x0d, 4);
    struct s3910_frame previous = {0};
    unsigned previous_mask = 0;
    const unsigned single[] = {1, 1, 513, 512, 0, 0};
    const unsigned prefix = sizeof single / sizeof single[0];
    for (unsigned n = 0; n <= prefix + (1u << S3910_CONTACTS); ++n) {
        // Hold ID 0 across a second finger, then permute all subsets and lift.
        unsigned mask = n < prefix ? single[n] : ((n - prefix) * 619u) & ((1u << S3910_CONTACTS) - 1);
        struct s3910_frame frame = {0};
        for (unsigned id = 0; id < S3910_CONTACTS; ++id)
            frame.contact[id] = (struct s3910_contact){100 + id, 200 - id, (mask >> id) & 1};
        uint8_t report[62];
        s3910_hid_report(&frame, &previous, report);
        check_collection_event(data, report, mask, previous_mask);
        unsigned seen = 0, touching = 0, count = 0;
        for (unsigned slot = 0; slot < S3910_CONTACTS; ++slot) {
            unsigned collection = 2 + slot;
            HIDUsage flags[3];
            UInt32 length = 3;
            OSStatus rc = HIDGetButtonsOnPage(kHIDInputReport, 0x0d, collection, flags, &length,
                                              data, report, sizeof report);
            if (slot >= report[61]) {
                assert(rc == kHIDUsageNotFoundErr && length == 0);
                continue;
            }
            assert(rc == 0 && (length == 2 || length == 3));
            assert(flags[length - 1] == 0x37 && flags[length - 2] == 0x47);
            unsigned id = value(data, report, collection, 0x0d, 0x51);
            assert(id < S3910_CONTACTS && !(seen & (1u << id)));
            seen |= 1u << id;
            if (length == 3) {
                assert(flags[0] == 0x42);
                touching |= 1u << id;
            }
            ++count;
        }
        assert(count == report[61] && seen == (mask | previous_mask) && touching == mask);
        previous = frame;
        previous_mask = mask;
    }
    assert(HIDCloseReportDescriptor(data) == 0);
}

static void check_buttons(void) {
    HIDPreparsedDataRef data = open_descriptor(buttonsDescriptor, sizeof buttonsDescriptor, 1, 6);
    check_length(data, 1, 9);
    check_length(data, 2, 2);
    const struct { uint8_t bit; HIDUsage page, usage; } physical[] = {
        { PAGANI_KEY_POWER, 0x0c, 0x30 }, { PAGANI_KEY_VOLUME_UP, 0x0c, 0xe9 },
        { PAGANI_KEY_VOLUME_DOWN, 0x0c, 0xea }, { PAGANI_REPORT_RING, 0x0b, 0x2e },
    };
    for (unsigned i = 0; i < sizeof physical / sizeof physical[0]; ++i) {
        for (unsigned down = 0; down <= 1; ++down) {
            uint8_t report[2] = {2, down ? physical[i].bit : 0};
            HIDUsage usages[8];
            UInt32 count = sizeof usages / sizeof usages[0];
            OSStatus status = HIDGetButtonsOnPage(kHIDInputReport, physical[i].page, 0, usages, &count,
                                                  data, report, sizeof report);
            assert(status == (down ? kHIDSuccess : kHIDUsageNotFoundErr));
            assert(count == down && (!down || usages[0] == physical[i].usage));
        }
    }
    assert(HIDCloseReportDescriptor(data) == 0);
}

int main(void) {
    check_sparse_reports();
    check_touch();
    check_buttons();
    return 0;
}
