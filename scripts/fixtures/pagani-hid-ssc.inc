// SPDX-License-Identifier: BSD-2-Clause-Patent
// Transport boundary of the serial sensor worker. Discovery, demand and HID
// lifecycle below all use production code. Capture the outbound QMI requests.
struct SensorRouter : IOService {
    uint64_t now = 10;
    uint32_t generation = 1;
    struct Request { unsigned conn; uint16_t txn; uint32_t message; };
    std::vector<Request> requests;
    unsigned wakes = 0;
    static uint64_t milliseconds(IOService *owner) { return static_cast<SensorRouter *>(owner)->now; }
    static void wake(IOService *owner, unsigned) { ++static_cast<SensorRouter *>(owner)->wakes; }
    static int send(IOService *owner, uint32_t generation, unsigned conn, uint32_t node, uint32_t port,
                    const uint8_t *data, uint32_t length) {
        auto &router = *static_cast<SensorRouter *>(owner);
        assert(generation == router.generation && node == 5 && port == 26 && conn <= 3);
        SscQmi qmi{};
        assert(!ssc_qmi_parse(data, length, &qmi) && qmi.message == SSC_QMI_REQ);
        uint32_t n;
        const auto *tlv = ssc_qmi_tlv(&qmi, 1, &n);
        assert(tlv && n >= 2);
        SpbIn body;
        spb_in(&body, tlv + 2, n - 2);
        uint32_t field, wire, message = 0;
        while (spb_next(&body, &field, &wire) == 1) {
            if (field == 2) assert(!spb_fixed32_value(&body, wire, &message));
            else assert(!spb_skip(&body, wire));
        }
        assert(message);
        router.requests.push_back({conn, qmi.transaction, message});
        return 0;
    }
};

static std::vector<uint8_t> indication(const SscSuid &source, unsigned event,
                                       const uint8_t *payload, unsigned length) {
    uint8_t bytes[192];
    SpbOut out;
    spb_out(&out, bytes, sizeof bytes);
    auto mark = spb_open(&out, 1);
    spb_put_fixed64(&out, 1, source.low);
    spb_put_fixed64(&out, 2, source.high);
    spb_close(&out, mark);
    mark = spb_open(&out, 2);
    spb_put_fixed32(&out, 1, event);
    spb_put_fixed64(&out, 2, 19200000);
    spb_put_bytes(&out, 3, payload, length);
    spb_close(&out, mark);
    uint32_t n = spb_done(&out);
    assert(n && n + 5 < 256);
    std::vector<uint8_t> packet{4, 0, 0, 0x21, 0, uint8_t(n + 5), 0, 2, uint8_t(n + 2), 0, uint8_t(n), 0};
    packet.insert(packet.end(), bytes, bytes + n);
    return packet;
}

static std::vector<uint8_t> discovery(const char *type, uint64_t low = 0x1234) {
    uint8_t bytes[64];
    SpbOut out;
    spb_out(&out, bytes, sizeof bytes);
    spb_put_string(&out, 1, type);
    auto mark = spb_open(&out, 2);
    spb_put_fixed64(&out, 1, low);
    spb_put_fixed64(&out, 2, 0x5678);
    spb_close(&out, mark);
    return indication(ssc_suid_lookup, SSC_MSG_SUID_EVENT, bytes, spb_done(&out));
}

static void checkSession() {
    SensorRouter router;
    PaganiMotionSession session;
    SfxAxes axes[3]{};
    PaganiMotionSession::Transport ops{SensorRouter::milliseconds, SensorRouter::send, SensorRouter::wake};
    assert(session.start(&router, ops, axes) && !session.start(&router, ops, axes));
    session.tick();
    assert(router.requests.empty() && router.children.empty());
    session.server(true, 5, 26, 0, 1);
    assert(router.requests.size() == 1 && router.requests.back().message == SSC_MSG_SUID_REQ);
    auto feed = [&](unsigned conn, const auto &packet) {
        session.receive(router.generation, conn, 5, 26, std::data(packet), std::size(packet), 24001234);
    };
    auto answer = [&](unsigned conn, unsigned message) {
        auto found = std::find_if(router.requests.rbegin(), router.requests.rend(),
                                  [&](const auto &r) { return r.conn == conn; });
        assert(found != router.requests.rend() && found->message == message);
        const auto req = *found;
        const uint8_t packet[] = {2, uint8_t(req.txn), uint8_t(req.txn >> 8), 0x20, 0, 18, 0,
                                  2, 4, 0, 0, 0, 0, 0, 0x10, 8, 0, uint8_t(conn + 10), 0, 0, 0, 0, 0, 0, 0};
        feed(conn, packet);
    };
    const auto accel = discovery("accel");
    router.attachFailures = 1;
    router.startFailures = 1;
    feed(0, discovery("pressure"));
    assert(router.children.empty());
    feed(0, accel);
    assert(router.children.empty() && router.attaches == 0 && session.tick() == 1000);
    router.now += 1000;
    assert(session.tick() == 1000 && router.attaches == 1 && router.detaches == 1);
    router.now += 1000;
    session.tick();
    assert(router.children.size() == 1);
    auto *first = router.children.front();
    feed(0, accel);
    session.server(true, 5, 26, 0, 1);
    assert(router.children.size() == 1 && router.children.front() == first);
    feed(1, samplePacket);
    assert(!first->reports);
    IOMemoryDescriptor interval{{1, 0x20, 0x4e, 0, 0}};
    assert(first->setReport(&interval, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess && router.wakes == 1);
    // The QMI replies can race the timer. Complete the outstanding attribute
    // request using its wire transaction, then accept the report interval.
    answer(1, SSC_MSG_ATTR_REQ);
    // AVAILABLE=true (sns_std_attr_event), no advertised rates.
    uint8_t available[] = {10, 8, 8, 3, 18, 4, 10, 2, 40, 1};
    feed(1, indication({0x1234, 0x5678}, SSC_MSG_ATTR_EVENT, available, sizeof available));
    session.tick();
    answer(1, SSC_MSG_SENSOR_CONFIG);
    feed(1, samplePacket);
    assert(first->reports == 1 && first->stamp == 24001234);
    std::vector<uint8_t> wrongClient(std::begin(samplePacket), std::end(samplePacket));
    wrongClient.insert(wrongClient.begin() + 7, {1, 8, 0, 99, 0, 0, 0, 0, 0, 0, 0});
    wrongClient[5] += 11;
    feed(1, wrongClient);
    assert(first->reports == 1);
    wrongClient[10] = 11;
    feed(1, wrongClient);
    assert(first->reports == 2);
    interval.bytes = {1, 0, 0, 0, 0};
    assert(first->setReport(&interval, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess);
    session.tick();
    answer(1, SSC_MSG_DISABLE_REQ);
    feed(1, samplePacket);
    assert(first->reports == 2);
    interval.bytes[1] = 10;
    assert(first->setReport(&interval, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess);
    feed(0, discovery("gyro", 0x2234));
    feed(0, discovery("mag", 0x3234));
    assert(router.children.size() == 3);
    ++router.generation;
    session.server(true, 5, 26, 0, 2);
    assert(router.terminations == 3 && first->isInactive());
    assert(first->setReport(&interval, kIOHIDReportTypeFeature, 1) == kIOReturnOffline);
    session.receive(1, 0, 5, 26, accel.data(), accel.size(), 77);
    assert(router.children.size() == 3);
    feed(0, accel);
    assert(router.children.size() == 4);
    auto *fresh = router.children.back();
    assert(!static_cast<PaganiMotionDevice *>(fresh)->intervalMicroseconds());
    while (router.children.front() != fresh) router.children.front()->finishTermination();
    session.tick();
    feed(1, samplePacket);
    assert(!fresh->reports);
    assert(fresh->setReport(&interval, kIOHIDReportTypeFeature, 1) == kIOReturnSuccess);
    session.receive(1, 1, 5, 26, samplePacket, sizeof samplePacket, 77);
    session.receive(2, 1, 5, 27, samplePacket, sizeof samplePacket, 77);
    session.receive(2, 1, 5, 26, samplePacket, sizeof samplePacket, 0);
    assert(!fresh->reports);
    feed(1, samplePacket);
    assert(fresh->reports == 1 && fresh->stamp == 24001234);
    available[9] = 0;
    feed(1, indication({0x1234, 0x5678}, SSC_MSG_ATTR_EVENT, available, sizeof available));
    assert(fresh->isInactive());
    fresh->finishTermination();
    session.server(false, 0, 0, 0, 3);
    session.stop();
    session.stop();
    feed(0, accel);
    assert(router.children.empty() && router.attaches == router.detaches);
    puts("PASS SSC lifecycle: discovery, attach/start retry, interval config and disable, stale client and generation, asynchronous retirement");
}
