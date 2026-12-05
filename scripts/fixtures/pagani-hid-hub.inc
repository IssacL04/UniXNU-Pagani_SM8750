// SPDX-License-Identifier: BSD-2-Clause-Patent
// Run the production worker with deterministic thread/wait and QRTR boundaries.
#include "PaganiAdsp.h"
using wait_result_t = int;
using thread_t = int;
using event_t = void *;
enum { THREAD_UNINT, kMillisecondScale, THREAD_AWAKENED, THREAD_CONTINUE_NULL, KERN_SUCCESS = 0 };
static unsigned hubEnabled = 0, hubWaits = 0, hubCloses = 0, hubBlocks = 0, openAttempts = 0;
static bool failThread = false;
static void (*entryPoint)(void *, wait_result_t);
static void *entryContext;
static bool PE_parse_boot_argn(const char *key, void *out, size_t size) {
    if (strcmp(key, "pagani-adsp")) return false;
    assert(size == sizeof(hubEnabled));
    memcpy(out, &hubEnabled, size);
    return true;
}
static int kernel_thread_start(decltype(entryPoint) fn, void *ctx, thread_t *thread) {
    if (failThread) return 1;
    entryPoint = fn;
    entryContext = ctx;
    *thread = 1;
    return KERN_SUCCESS;
}
static thread_t current_thread() { return 1; }
static void thread_deallocate(thread_t) {}
static void thread_terminate(thread_t) {}
static void thread_set_thread_name(thread_t, const char *) {}
static uint64_t mach_absolute_time() { return 24001234 + hubWaits; }
static void absolutetime_to_nanoseconds(uint64_t ticks, uint64_t *ns) { *ns = ticks; }
static void thread_wakeup(event_t) {}
static void clear_wait(thread_t, int) {}
static void assert_wait_timeout(event_t, int, uint32_t, int);
static void thread_block(int) { ++hubBlocks; }
#include "PaganiMotionHub.cpp"

struct PaganiAdspQrtrGroup {
    uint64_t (*clock)();
    void (*signal)(void *);
    void *context;
    bool up = false;
    uint32_t generation = 1;
    std::vector<uint8_t> data;
} static hubPort;
static SensorRouter hubRouter;
PaganiAdspQrtrGroup *pagani_adsp_qrtr_group_open(uint32_t svc, uint32_t instance, unsigned connections,
                                                uint64_t (*clock)(), void (*signal)(void *), void *context) {
    assert(svc == SSC_QMI_SERVICE && instance == PAGANI_ADSP_QRTR_ANY && connections == 4);
    if (++openAttempts == 1) return nullptr;
    hubPort.clock = clock;
    hubPort.signal = signal;
    hubPort.context = context;
    return &hubPort;
}
int pagani_adsp_qrtr_group_poll(PaganiAdspQrtrGroup *g, PaganiAdspQrtrServer *s, PaganiAdspQrtrPacket *p) {
    assert(g == &hubPort);
    *s = {5, 26, 1, g->generation};
    p->length = g->data.size();
    if (p->length) {
        p->connection = 0;
        p->timestamp = g->clock();
        memcpy(p->bytes, g->data.data(), p->length);
        g->data.clear();
    }
    return g->up;
}
int pagani_adsp_qrtr_group_send(PaganiAdspQrtrGroup *g, unsigned conn, uint32_t generation, uint32_t node,
                                uint32_t port, const uint8_t *data, uint32_t length) {
    assert(g == &hubPort && g->up && generation == g->generation);
    hubRouter.generation = generation;
    return SensorRouter::send(&hubRouter, generation, conn, node, port, data, length);
}
void pagani_adsp_qrtr_group_close(PaganiAdspQrtrGroup *g) { assert(g == &hubPort); ++hubCloses; }

static IOService hubPlatform;
static void assert_wait_timeout(event_t, int, uint32_t delay, int) {
    auto *hub = static_cast<PaganiMotionHub *>(entryContext);
    switch (++hubWaits) {
    case 1: assert(delay == 1000); return; // DSP registry initialization races the service match.
    case 2: hubPort.up = true; break;
    case 3:
        assert(!hubRouter.requests.empty() && hubRouter.requests.front().message == SSC_MSG_SUID_REQ);
        hubPort.data = discovery("accel");
        break;
    case 4:
        assert(hub->children.size() == 1 && !hub->children.front()->inactive);
        ++hubPort.generation; // Same endpoint, new service generation.
        hubPort.data = discovery("gyro");
        break;
    case 5:
        assert(hub->children.size() == 2 && hub->children.front()->inactive && !hub->children.back()->inactive);
        hub->stop(&hubPlatform);
        return;
    default: assert(false);
    }
    hubPort.signal(hubPort.context); // Signal between assert_wait and thread_block.
}
static void checkHub() {
    PaganiMotionHub disabled;
    assert(!disabled.start(&hubPlatform) && !entryPoint && !disabled.getWorkLoop());
    hubEnabled = 1;
    failThread = true;
    PaganiMotionHub failed;
    assert(!failed.start(&hubPlatform) && failed.refs == 1);
    failed.free();
    failThread = false;
    PaganiMotionHub hub;
    assert(hub.start(&hubPlatform) && hub.getWorkLoop() && hub.refs == 2);
    entryPoint(entryContext, 0);
    assert(hubWaits == 5 && hubBlocks == 1 && hubCloses == 1 && hub.refs == 1 && hub.terminations == 2);
    while (!hub.children.empty()) hub.children.front()->finishTermination();
    hub.free();
    puts("PASS native motion worker: late transport, discovery, same-address restart, wake and teardown");
}
