#include <kern/thread.h>
#include <arm/cpu_data_internal.h>
#include <arm/rtclock.h>
#include <arm/cpu_capabilities.h>

/* Keep the host's simulated CPU and clock state aligned with this kernel ABI. */
const unsigned long timer_layout[] = {
	__builtin_offsetof(struct thread, machine.CpuDatap),
	__builtin_offsetof(cpu_data_t, cpu_base_timebase),
	__builtin_offsetof(rtclock_data_t, rtc_base.abstime),
	_COMM_PAGE64_BASE_ADDRESS,
};
