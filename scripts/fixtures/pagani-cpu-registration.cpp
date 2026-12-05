// Exercise the selected ArmCpu registration callback with concurrent IOKit matches.
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <thread>
#include <vector>

constexpr unsigned ARMCPU_SMP_SLOTS = 8;
struct { unsigned num_cpus; } topology;
static const auto *ml_get_topology_info() { return &topology; }
static std::atomic<unsigned> completions{0}, publications{0};
constexpr char gIOAllCPUInitializedKey[] = "IOAllCPUInitialized";
constexpr bool kOSBooleanTrue = true;
static void ml_cpu_init_completed() { assert(completions.fetch_add(1) == 0); }

struct IOService {
    static void publishResource(const char *key, bool value) {
        assert(key == gIOAllCPUInitializedKey && value && completions == 1);
        assert(publications.fetch_add(1) == 0);
    }
};

/* REGISTRATION */

int main(int argc, char **argv) {
    assert(argc == 3);
    const unsigned count = static_cast<unsigned>(std::atoi(argv[1]));
    topology.num_cpus = count;
    const unsigned ready = std::strcmp(argv[2], "all") == 0 ? 0 : count - 1;
    for (unsigned cpu = ready; cpu > 0; --cpu) {
        noteCpuRegistration(cpu);
        noteCpuRegistration(cpu);
    }
    noteCpuRegistration(count);
    assert(completions == 0 && publications == 0);

    std::atomic<bool> go{false};
    std::vector<std::thread> workers;
    for (unsigned i = 0; i < count + 4; ++i) {
        workers.emplace_back([&, i] {
            while (!go.load(std::memory_order_acquire)) { std::this_thread::yield(); }
            noteCpuRegistration(i % count);
        });
    }
    go.store(true, std::memory_order_release);
    for (auto &worker : workers) { worker.join(); }
    assert(completions == 1 && publications == 1);
}
