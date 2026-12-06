/* Independent verifier for the pointers written by the real arm_init.o. */
#include <stdint.h>
#include <ptrauth.h>

struct expected_fixup {
	uint32_t site, target;
	uint16_t diversity;
	uint8_t address_diverse, key;
};
_Static_assert(sizeof(struct expected_fixup) == 12, "host table layout");
uint32_t verify_kc_pointers(uintptr_t, const struct expected_fixup *, uint32_t, uint32_t[4]);

uint32_t
verify_kc_pointers(uintptr_t base, const struct expected_fixup *fixups, uint32_t n, uint32_t signed_counts[4])
{
	for (uint32_t i = 0; i < n; ++i) {
		const struct expected_fixup *f = &fixups[i];
		uintptr_t location = base + f->site, target = base + f->target, value;
		__builtin_memcpy(&value, (const void *)location, sizeof(value));
		if (f->key == 0xfe) {
			/* OSRuntime gives initializers and terminators the void(void) function ABI. */
			value = (uintptr_t)__builtin_ptrauth_auth((void *)value, ptrauth_key_function_pointer,
			    ptrauth_function_pointer_type_discriminator(void (*)(void)));
		} else if (f->key < 4) {
			uintptr_t disc = f->diversity;
			if (f->address_diverse) {
				disc = disc ? ptrauth_blend_discriminator((void *)location, disc) : location;
			}
			if (value != target) {
				++signed_counts[f->key];
			}
			switch (f->key) {
			case 0: value = (uintptr_t)__builtin_ptrauth_auth((void *)value, 0, disc); break;
			case 1: value = (uintptr_t)__builtin_ptrauth_auth((void *)value, 1, disc); break;
			case 2: value = (uintptr_t)__builtin_ptrauth_auth((void *)value, 2, disc); break;
			case 3: value = (uintptr_t)__builtin_ptrauth_auth((void *)value, 3, disc); break;
			}
		}
		if (value != target) {
			return i + 1;
		}
	}
	return 0;
}
