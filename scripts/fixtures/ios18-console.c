// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <assert.h>
#include <stdbool.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#undef NULL
#include "BootVideo.h"
VOID *EFIAPI ZeroMem(VOID *p, UINTN n) { return memset(p, 0, n); }
static EFI_GRAPHICS_OUTPUT_PROTOCOL mFrameBuffer;
#define DEBUG(args) ((void)0)
#include "gop.inc"

// Select the LP64 ARM source branches after including the native host headers.
#undef __x86_64__
typedef int boolean_t;
typedef uintptr_t vm_offset_t, vm_map_offset_t, vm_size_t;
#include "xnu-types.inc"
#include "iso_font.c"

static struct { PE_Video video; } PE_state;
static uint32_t *fb;
static const uintptr_t fb_pa = FB_BASE;
static size_t frame_bytes, maps, allocations;
static bool serial_console;
static char *command_line;
static char *PE_boot_args(void) { return command_line; }
static bool console_is_serial(void) { return serial_console; }
static int switch_to_serial_console(void) { serial_console = true; return 0; }
static int disableConsoleOutput;
static struct { char msg_bufc[16]; unsigned msg_bufx; } messages, *msgbufp = &messages;

#define __unused __attribute__((unused))
#define OS_FALLTHROUGH __attribute__((fallthrough));
#define MACRO_BEGIN do {
#define MACRO_END } while (0)
#define LCK_GRP_DECLARE(name, description) static int name
typedef int lck_ticket_t;
#define lck_ticket_init(lock, group) (*(lock) = 0)
#define lck_ticket_lock(lock, group) assert((*(lock))++ == 0)
#define lck_ticket_unlock(lock) assert(--(*(lock)) == 0)
#define simple_lock_init(lock, group) ((void)0)
#define simple_lock(lock, group) ((void)0)
#define simple_unlock(lock) ((void)0)
#define Z_WAITOK 1
static void *kalloc_data(size_t size, int flags) { assert(flags == Z_WAITOK); ++allocations; return malloc(size); }
#define kfree_data(ptr, size) free(ptr)
#define round_page(n) (((n) + 4095ul) & ~4095ul)
#define TEST_PAGE_SIZE_4K 1
#define VM_MAP_NULL NULL
#define VM_WIMG_IO 1
#define VM_WIMG_WCOMB 6
static void *kernel_map;
#define pmap_remove(...) abort()
#define kmem_free(...) abort()
#define kprintf(...) ((void)0)
static uintptr_t ml_io_map_unmappable(uintptr_t pa, size_t size, unsigned flags) {
    assert(pa == fb_pa && size == round_page(frame_bytes));
    assert(flags == VM_WIMG_IO || flags == VM_WIMG_WCOMB);
    ++maps;
    return (uintptr_t)fb;
}

static void video_scroll_up(void *start, void *end, void *dest) {
    memmove(dest, start, (uintptr_t)end - (uintptr_t)start);
}
static void video_scroll_down(void *start, void *end, void *dest) {
    size_t bytes = (uintptr_t)start - (uintptr_t)end;
    memmove((char *)dest - bytes, end, bytes);
}
// The firmware hands over one static GOP mode. No graphical spinner or timer is registered.
static void *vc_progress, *vc_clut8;
static bool vc_progress_enable;
static unsigned vc_uiscale;
enum { kMaxProgressData = 3 };
static vc_progress_user_options vc_progress_options, vc_user_options;
static void vc_progress_set(bool enable, unsigned delay) { assert(!vc_progress && !enable); }
#define thread_call_enter_delayed(...) abort()
#include "xnu-console.inc"

static void check_for_panic_log(void) {}
static void PE_initialize_console(PE_Video *v, int op) { initialize_screen(v, op); }
static void (*PE_putc)(char);
static void console_write_char(char c) {
    if (!serial_console && !disableConsoleOutput) {
        if (c == '\n') vcputc('\r');
        vcputc(c);
    }
}
#include "xnu-boot.inc"

static unsigned startup_debug;
enum { STARTUP_DEBUG_VERBOSE = 1 };
static startup_subsystem_id_t startup_phase, initialized;
static struct startup_entry {
    startup_subsystem_id_t subsystem;
    void (*func)(const void *);
    const void *arg;
} *startup_entry_cur, *startup_entries_end;
static char report[100];
static void mark_initialized(const void *phase) { initialized = *(const startup_subsystem_id_t *)phase; }
static void kernel_bootstrap_log(const char *message) { (void)message; }
static void progress_printf(const char *fmt, ...) {
    assert(startup_phase == initialized);
    va_list args;
    va_start(args, fmt);
    int n = vsnprintf(report, sizeof(report), fmt, args);
    va_end(args);
    assert(n > 0 && (size_t)n < sizeof(report));
    for (char *p = report; *p; ++p) PE_putc(*p);
}
#define printf progress_printf
#include "xnu-startup.inc"
#undef printf

static void expect_glyph(unsigned col, unsigned row, unsigned char ch, unsigned stride) {
    for (unsigned y = 0; y < ISO_CHAR_HEIGHT; ++y) {
        unsigned bits = iso_font[ch * ISO_CHAR_HEIGHT + y];
        for (unsigned x = 0; x < ISO_CHAR_WIDTH; ++x) {
            uint32_t pixel = fb[(size_t)(row * ISO_CHAR_HEIGHT + y) * stride + col * ISO_CHAR_WIDTH + x];
            uint32_t expected = (bits & (1u << x)) ? vc_color_fore : vc_color_back;
            if (pixel != expected) {
                fprintf(stderr, "cell (%u,%u) '%c' pixel (%u,%u) got %#x expected %#x; cursor (%u,%u)\n",
                        col, row, ch, x, y, pixel, expected, gc_x, gc_y);
                abort();
            }
        }
    }
}

static void check_progress(bool early, unsigned stride) {
    const startup_subsystem_id_t phases[] = { STARTUP_SUB_PMAP_STEAL, STARTUP_SUB_KMEM, STARTUP_SUB_ZALLOC,
        STARTUP_SUB_OSLOG, STARTUP_SUB_MACH_IPC, STARTUP_SUB_THREAD_CALL, STARTUP_SUB_SYSCTL };
    const char *names[] = {"pmap_steal", "kmem", "zalloc", "oslog", "mach_ipc", "thread_call", "sysctl"};
    for (unsigned i = 0; i < sizeof(phases)/sizeof(phases[0]); ++i) {
        struct startup_entry entry = {phases[i], mark_initialized, &phases[i]};
        startup_entry_cur = &entry; startup_entries_end = &entry + 1;
        report[0] = 0;
        kernel_startup_initialize_upto(phases[i]);
        assert(initialized == phases[i] && !allocations);
        if (early) {
            char wanted[100] = "XNU [";
            for (unsigned p = STARTUP_SUB_KPRINTF + 1; p <= STARTUP_SUB_SYSCTL; ++p)
                strcat(wanted, p <= phases[i] ? "#" : ".");
            strcat(wanted, "] "); strcat(wanted, names[i]); strcat(wanted, "\n");
            assert(!strcmp(report, wanted));
            for (unsigned x = 0; wanted[x] != '\n'; ++x) expect_glyph(x, i + 1, wanted[x], stride);
        } else {
            assert(!report[0]);
        }
    }
}

int main(int argc, char **argv) {
    assert(argc == 6);
    command_line = argv[1];
    bool display = atoi(argv[2]), serial = atoi(argv[3]);
    serial_console = serial;
    unsigned stride = atoi(argv[4]);
    bool early = atoi(argv[5]);
    frame_bytes = (size_t)stride * HEIGHT * 4;
    uint32_t *guard = malloc(frame_bytes + 8);
    assert(guard);
    memset(guard, 0x59, frame_bytes + 8);
    fb = guard + 1;
    EFI_GRAPHICS_OUTPUT_MODE_INFORMATION info = {0};
    EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE desc = { .Info = &info };
    mFrameBuffer.Mode = &desc;
    assert(SetFrameBufferModeDetails(fb_pa, WIDTH, HEIGHT, 32) == EFI_SUCCESS);
    assert(info.PixelsPerScanLine == WIDTH && desc.FrameBufferSize == (size_t)WIDTH * HEIGHT * 4);
    if (stride != WIDTH) {
        info.PixelsPerScanLine = stride;
        desc.FrameBufferSize = frame_bytes;
    }
    UINT64 video[6];
    if (display) {
        assert(DarwinBootVideoFromGop(&mFrameBuffer, video) == EFI_SUCCESS);
        PE_state.video = (PE_Video){ .v_baseAddr = video[0], .v_display = video[1], .v_rowBytes = video[2],
            .v_width = video[3], .v_height = video[4], .v_depth = video[5] };
    }
    PE_create_console();
    PE_init_printf(FALSE);
    assert(maps == display && !allocations);
    assert(gc_graphics_boot == (display && !early && !serial));
    PE_putc('X');
    if (early) {
        assert(gc_enabled && gc_acquired);
        expect_glyph(0, 0, 'X', stride);
        PE_putc('\n');
        check_progress(true, stride);
        unsigned col = WIDTH / ISO_CHAR_WIDTH - 1, row = HEIGHT / ISO_CHAR_HEIGHT - 1;
        char move[32];
        snprintf(move, sizeof(move), "\033[%u;%uH", row + 1, col + 1);
        for (char *p = move; *p; ++p) vcputc(*p);
        vcputc('X');
        gc_hide_cursor(gc_x, gc_y);
        expect_glyph(col, row, 'X', stride);
        // One pass leaves a pending wrap, the other an incomplete VT100 escape.
        if (stride != WIDTH) { PE_putc(27); PE_putc('['); PE_putc('3'); }
        kernel_map = &messages;
        messages.msg_bufc[0] = 'K'; messages.msg_bufx = 1;
        PE_init_printf(TRUE);
        assert(gc_enabled && gc_acquired && allocations && maps == 1);
        expect_glyph(0, 0, 'K', stride);
        vcputc('X');
        expect_glyph(1, 0, 'X', stride);
        for (unsigned y = 0; y < HEIGHT; ++y)
            for (unsigned x = WIDTH; x < stride; ++x) assert(fb[(size_t)y * stride + x] == 0x59595959);
    } else {
        check_progress(false, stride);
        assert(!gc_enabled && serial_console == (serial || !display));
        for (size_t i = 0; i < frame_bytes / 4; ++i) assert(fb[i] == 0x59595959);
    }
    assert(guard[0] == 0x59595959 && guard[frame_bytes / 4 + 1] == 0x59595959);
    free(guard);
}
