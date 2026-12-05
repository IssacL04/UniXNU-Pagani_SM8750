/* Test-only entry points, compiled with the selected Darwin 24 headers and ABI. */
#include <vm/vm_shared_region_internal.h>
#include <arm/misc_protos.h>
#include <ptrauth.h>
#include "slide-sanity.inc"

int PAGE_SHIFT_CONST;
int check_geometry(void *info, size_t size, int shift);
int check_page(vm_shared_region_slide_info_entry_t info, uint64_t *output, const uint64_t *original,
    uint64_t user_page, uint32_t index, uint32_t slide, uint32_t signed_counts[2]);
/* Only the rejected geometry logs. Trap if the standalone image tries to run
 * kernel startup callbacks, the slide v1 task lookup, or an overflow handler. */
__asm__(".text\n.p2align 2\n.globl _printf\n_printf: ret\n"
    ".globl _current_task, ___ubsan_handle_add_overflow_minimal, ___zone_site_register\n"
    ".globl _kernel_startup_tunable_init, _lck_grp_startup_init, _lck_mtx_startup_init, _zone_create_startup\n"
    "_current_task:\n___ubsan_handle_add_overflow_minimal:\n___zone_site_register:\n"
    "_kernel_startup_tunable_init:\n_lck_grp_startup_init:\n_lck_mtx_startup_init:\n_zone_create_startup: brk #0");

int
check_geometry(void *info, size_t size, int shift)
{
	PAGE_SHIFT_CONST = shift;
	return vm_shared_region_slide_sanity_check_v5(info, size);
}

/* The test CPU owns both keys. Check the key selector that XNU passes to pmap. */
void *
pmap_sign_user_ptr(void *value, ptrauth_key key, uint64_t discriminator, uint64_t jop_key)
{
	if (jop_key != 0x18) {
		__builtin_trap();
	}
	switch (key) {
	case ptrauth_key_asia:
		return ptrauth_sign_unauthenticated(value, ptrauth_key_asia, discriminator);
	case ptrauth_key_asda:
		return ptrauth_sign_unauthenticated(value, ptrauth_key_asda, discriminator);
	default:
		__builtin_trap();
	}
}

int
check_page(vm_shared_region_slide_info_entry_t info, uint64_t *output, const uint64_t *original,
    uint64_t user_page, uint32_t index, uint32_t slide, uint32_t signed_counts[2])
{
	struct vm_shared_region_slide_info si = {
		.si_slide = slide, .si_ptrauth = true, .si_slide_info_entry = info,
	};
	if (vm_shared_region_slide_page(&si, (vm_offset_t)output, user_page, index, 0x18) != KERN_SUCCESS) {
		return -1;
	}
	unsigned next = info->v5.page_starts[index];
	int fixups = 0;
	for (unsigned offset = 0; offset < info->v5.page_size; offset += sizeof(uint64_t)) {
		uint64_t raw = original[offset / 8], actual = output[offset / 8];
		if (offset != next) {
			if (raw != actual) {
				return -2;
			}
			continue;
		}
		uint64_t target = info->v5.value_add + slide + (raw & ((1ULL << 34) - 1));
		if (raw >> 63) {
			unsigned data_key = (raw >> 51) & 1;
			if (actual != target) {
				++signed_counts[data_key];
			}
			uintptr_t disc = (uint16_t)(raw >> 34);
			if ((raw >> 50) & 1) {
				disc = ptrauth_blend_discriminator((void *)(user_page + offset), disc);
			}
			actual = (uintptr_t)(data_key ?
			    __builtin_ptrauth_auth((void *)actual, ptrauth_key_asda, disc) :
			    __builtin_ptrauth_auth((void *)actual, ptrauth_key_asia, disc));
		} else {
			target |= ((raw >> 34) & 0xff) << 56;
		}
		if (target != actual) {
			return -3;
		}
		++fixups;
		unsigned distance = (raw >> 52) & 0x7ff;
		next = distance ? offset + distance * 8 : 0xffff;
	}
	return next == 0xffff ? fixups : -4;
}
