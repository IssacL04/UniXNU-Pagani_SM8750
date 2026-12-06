/* Test-only entry points, compiled with the selected Darwin 24 headers and ABI. */
#include <vm/vm_shared_region_internal.h>
#include <arm/misc_protos.h>
#include <ptrauth.h>
#include "slide-sanity.inc"

int PAGE_SHIFT_CONST;
int check_geometry(void *info, size_t size, int shift);
int check_page(vm_shared_region_slide_info_entry_t info, uint64_t *output, const uint64_t *original,
    uint64_t user_page, uint32_t index, uint32_t slide, uint32_t signed_counts[2]);
kern_return_t slide_page(vm_shared_region_slide_info_entry_t info, uint64_t *output,
    uint64_t user_page, uint32_t index, uint32_t slide, uint64_t region);

/* The rejected page geometry logs to the early console. */
__asm__(".text\n.p2align 2\n.globl _printf\n_printf: ret");

int
check_geometry(void *info, size_t size, int shift)
{
	PAGE_SHIFT_CONST = shift;
	return vm_shared_region_slide_sanity_check_v5(info, size);
}

kern_return_t
slide_page(vm_shared_region_slide_info_entry_t info, uint64_t *output, uint64_t user_page,
    uint32_t index, uint32_t slide, uint64_t region)
{
	struct vm_shared_region_slide_info si = {
		.si_slide = slide, .si_ptrauth = true, .si_slide_info_entry = info,
	};
	return vm_shared_region_slide_page(&si, (vm_offset_t)output, user_page, index, region);
}

/* Executed at EL0 with the target process's keys after the pager has finished. */
int
check_page(vm_shared_region_slide_info_entry_t info, uint64_t *output, const uint64_t *original,
    uint64_t user_page, uint32_t index, uint32_t slide, uint32_t signed_counts[2])
{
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
			++signed_counts[data_key];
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
